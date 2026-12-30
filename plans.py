"""Plan screen API: make a dinner plan, change it, and read it back.

Every version of a plan is saved in the chat history, so a refresh or a closed
browser does not lose it.
"""

import json
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database import get_db
from graph.workflow import grocery_workflow
from models import AgentRun, ChatMessage, ChatSession
from security import CHAT_RATE_LIMIT, MAX_MESSAGE_CHARS, enforce_rate_limit, require_owner_token


router = APIRouter(prefix="/api/plans")
SRI_LANKA = timezone(timedelta(hours=5, minutes=30))


class PlanRequest(BaseModel):
    message: Optional[str] = Field(default=None, min_length=1, max_length=MAX_MESSAGE_CHARS)
    people: Optional[int] = Field(default=None, ge=1, le=20)
    days: Optional[int] = Field(default=None, ge=1, le=7)
    budget: Optional[float] = Field(default=None, ge=500, le=50000)
    avoid: list[str] = Field(default_factory=list, max_length=30)


class ChangeRequest(BaseModel):
    message: Optional[str] = Field(default=None, min_length=1, max_length=MAX_MESSAGE_CHARS)
    day: Optional[int] = Field(default=None, ge=1, le=7)
    avoid: Optional[str] = Field(default=None, max_length=40)
    cheaper: bool = False


def _day_name(start: str, day: int) -> str:
    return (date.fromisoformat(start) + timedelta(days=day - 1)).strftime("%A")


def _run(state: dict[str, Any]) -> dict[str, Any]:
    try:
        return grocery_workflow.invoke({"app": True, "city": "Galle", "trace": [], **state})
    except Exception as error:
        # Log server-side; never return internal exception text to the client.
        print(f"[plans] workflow failed: {error!r}")
        raise HTTPException(status_code=500, detail="Something went wrong while planning. Please try again.") from error


def _save(db: Session, session: ChatSession, asked: str, reply: str, payload: dict[str, Any]) -> dict[str, Any]:
    db.add(ChatMessage(session_id=session.id, role="user", content=asked))
    db.flush()
    db.add(ChatMessage(session_id=session.id, role="assistant", content=reply, payload_json=json.dumps(payload, default=str)))
    for event in payload["trace"]:
        db.add(AgentRun(
            session_id=session.id,
            agent_name=event["agent"],
            status=event["status"],
            summary=event["summary"],
            duration_ms=event["duration_ms"],
        ))
    session.updated_at = datetime.utcnow()
    db.commit()
    return _view(session.id, reply, payload)


def _view(plan_id: str, reply: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Only what the screen needs, in the screen's words."""
    plan = payload["plan"]
    return {
        "id": plan_id,
        "reply": reply,
        "answers": payload["answers"],
        "avoid": payload["avoid"],
        "total": round(plan["total_estimated_cost"]),
        "meals": [
            {
                "day": meal["day"],
                "day_name": _day_name(payload["start"], meal["day"]),
                "name": meal["recipe"],
                "description": meal["description"],
                "minutes": meal["cooking_time_minutes"],
                "foods": [item["product_name"] for item in meal["ingredients"]],
            }
            for meal in plan["meal_plan"]
        ],
        "shops": [
            {
                "name": shop["shop_name"],
                "total": round(shop["shop_total"]),
                "items": [
                    {"name": item["product"], "quantity": item["quantity"], "unit": item["unit"], "cost": round(item["item_cost"])}
                    for item in shop["items"]
                ],
            }
            for shop in plan["shopping_plan"]
        ],
        "not_sold": plan["unavailable_items"],
        "trace": [
            {
                "agent": event["agent"],
                # A Gemini error message is for the server log, not for visitors.
                "summary": event["summary"].split(" Fallback reason:")[0],
                "duration_ms": event["duration_ms"],
                "ai_used": bool(event.get("ai_used")),
            }
            for event in payload["trace"]
        ],
    }


def _load(db: Session, plan_id: str, owner_token: str) -> tuple[ChatSession, ChatMessage, dict[str, Any]]:
    session = db.query(ChatSession).filter(
        ChatSession.id == plan_id,
        ChatSession.owner_token == owner_token,
    ).first()
    message = session and db.query(ChatMessage).filter(
        ChatMessage.session_id == plan_id,
        ChatMessage.role == "assistant",
    ).order_by(ChatMessage.id.desc()).first()
    payload = json.loads(message.payload_json or "{}") if message else {}
    # An ordinary chat has no start date, so it is not a plan.
    if "start" not in payload:
        raise HTTPException(status_code=404, detail="Plan not found")
    return session, message, payload


@router.post("")
def create_plan(
    request: PlanRequest,
    http_request: Request,
    db: Session = Depends(get_db),
    owner_token: str = Depends(require_owner_token),
):
    enforce_rate_limit(http_request, owner_token, CHAT_RATE_LIMIT)
    if request.message:
        asked = request.message
        state = {"ask_missing": True, "user_request": asked}
    elif request.people and request.days and request.budget:
        asked = f"Plan {request.days} dinner(s) for {request.people} people under Rs. {request.budget:,.0f}"
        state = {
            "intent": "planning",
            "user_request": asked,
            "family_size": request.people,
            "days": request.days,
            "budget": request.budget,
            "shopping_mode": "balanced",
            "avoid_foods": request.avoid,
        }
    else:
        raise HTTPException(status_code=422, detail="Tell me the people, days and budget.")

    result = _run({**state, "db": db})
    if result.get("intent") == "ask":
        return {"missing": result["missing"], "answers": result["answers"], "avoid": result["avoid_foods"]}
    if result.get("error"):
        raise HTTPException(status_code=422, detail=result["error"])

    answers = {"people": result["family_size"], "days": result["days"], "budget": result["budget"]}
    session = ChatSession(id=str(uuid4()), owner_token=owner_token, title=asked[:58])
    db.add(session)
    db.flush()
    return _save(db, session, asked, result["assistant_response"], {
        "plan": result["shopping_result"],
        "answers": answers,
        "avoid": result.get("avoid_foods", []),
        "start": datetime.now(SRI_LANKA).date().isoformat(),
        "trace": result["trace"],
    })


@router.get("/{plan_id}")
def read_plan(plan_id: str, db: Session = Depends(get_db), owner_token: str = Depends(require_owner_token)):
    session, message, payload = _load(db, plan_id, owner_token)
    return _view(session.id, message.content, payload)


@router.post("/{plan_id}/change")
def change_plan(
    plan_id: str,
    request: ChangeRequest,
    http_request: Request,
    db: Session = Depends(get_db),
    owner_token: str = Depends(require_owner_token),
):
    enforce_rate_limit(http_request, owner_token, CHAT_RATE_LIMIT)
    session, _, payload = _load(db, plan_id, owner_token)
    plan, answers = payload["plan"], payload["answers"]

    # A tapped button is already clear, so it does not need an AI call to read it.
    change = None
    if request.message:
        asked = request.message
    elif request.day:
        asked = f"Swap {_day_name(payload['start'], request.day)}"
        change = {"days": [request.day]}
    elif request.avoid:
        asked = f"No {request.avoid.lower()}"
        change = {"avoid_foods": [request.avoid]}
    elif request.cheaper:
        asked = "Make it cheaper"
        change = {"cheaper": True}
    else:
        raise HTTPException(status_code=422, detail="Tell me what to change.")

    result = _run({
        "db": db,
        "user_request": asked,
        "change": change,
        "current_plan": plan,
        "current_meals": [
            {**meal, "day_name": _day_name(payload["start"], meal["day"])} for meal in plan["meal_plan"]
        ],
        "shopping_result": plan,
        "avoid_foods": payload["avoid"],
        "family_size": answers["people"],
        "days": answers["days"],
        "budget": answers["budget"],
        "shopping_mode": "balanced",
        # One planning pass: re-planning the same dinner three times costs AI calls for little gain.
        "max_attempts": 1,
    })
    failed = bool(result.get("error"))
    return _save(db, session, asked, result["assistant_response"], {
        **payload,
        "plan": plan if failed else result["shopping_result"],
        "avoid": payload["avoid"] if failed else result["avoid_foods"],
        "trace": result["trace"],
    })
