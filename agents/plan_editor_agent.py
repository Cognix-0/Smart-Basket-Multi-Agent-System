"""Plan Editor Agent: works out what a family wants to change in a saved plan.

It only decides which dinners to replace and what the new ones may use. The
Meal Planner, Basket Optimizer and Critic then do their normal jobs, so a
changed plan goes through the same checks as a new one.
"""

import json
import time
from typing import Any, Dict

from pydantic import BaseModel, Field

from ai_service import fast_model, generate_structured
from agents.tools import cheapest_prices, foods_in, refused_foods, with_all_fish


class PlanChange(BaseModel):
    avoid_foods: list[str] = Field(default_factory=list)
    want_foods: list[str] = Field(default_factory=list)
    days: list[int] = Field(default_factory=list)
    cheaper: bool = False


HELP = (
    "Tell me a food to leave out, a day to change, or say cheaper. "
    "To change people, days or money, go back to the questions."
)


def _offline_change(text: str, meals: list[dict], catalog: list[str]) -> PlanChange:
    lowered = text.lower()
    avoid = refused_foods(text, catalog)
    return PlanChange(
        avoid_foods=avoid,
        want_foods=[food for food in foods_in(text, catalog) if food not in avoid],
        days=[meal["day"] for meal in meals if meal["day_name"].lower() in lowered],
        cheaper=not avoid and any(word in lowered for word in ("cheap", "less", "save", "money", "cost")),
    )


def _understand(state: Dict[str, Any], meals: list[dict], catalog: list[str]) -> tuple[PlanChange, bool]:
    text = state["user_request"]
    try:
        return generate_structured(
            PlanChange,
            json.dumps({
                "message": text,
                "plan": [{"day": meal["day"], "day_name": meal["day_name"], "dinner": meal["recipe"]} for meal in meals],
                "products": catalog,
            }),
            system_instruction=(
                "A Sri Lankan family wants to change a saved dinner plan. The message may be in English, Sinhala, or "
                "Singlish. Report only what it asks for. avoid_foods: foods to leave out. want_foods: foods they want "
                "added. For both, use exact names from products where one fits. days: day numbers of the dinners they "
                "want changed, only if they name a day or a dinner. cheaper: true if they want to spend less. "
                "If the message asks for none of these, return empty lists and false."
            ),
            model=fast_model(),
            temperature=0,
            thinking_level="MINIMAL",
        ), True
    except Exception:
        return _offline_change(text, meals, catalog), False


def edit_plan(state: Dict[str, Any]) -> Dict[str, Any]:
    started = time.perf_counter()
    meals = state["current_meals"]
    prices = cheapest_prices(state["db"])
    catalog = sorted(prices)
    ai_used = False
    if state.get("change"):
        change = PlanChange(**state["change"])
    else:
        change, ai_used = _understand(state, meals, catalog)

    def known(foods):
        wanted = {food.casefold() for food in foods}
        return [food for food in catalog if food.casefold() in wanted]

    def uses(meal, foods):
        return any(item["product_name"] in foods for item in meal["ingredients"])

    def cost(meal):
        return sum(prices.get(item["product_name"], 0) * item["quantity"] for item in meal["ingredients"])

    avoid, want = known(with_all_fish(known(change.avoid_foods))), known(change.want_foods)
    want = [food for food in want if food not in avoid]
    named_days = [meal["day"] for meal in meals if meal["day"] in change.days]
    avoid_foods = [food for food in state.get("avoid_foods", []) if food not in want]
    avoid_once: list[str] = []
    reply = HELP

    if named_days:
        # "No egg on Friday" is about Friday, not about the whole plan.
        days, avoid_once = named_days, avoid
    elif avoid:
        avoid_foods = sorted({*avoid_foods, *avoid})
        days = [meal["day"] for meal in meals if uses(meal, avoid)]
        reply = f"There is no {' or '.join(avoid).lower()} in your plan, and I will keep it that way."
    elif want:
        without = [meal for meal in meals if not uses(meal, want)]
        days = [without[0]["day"]] if without else []
        reply = f"Every dinner already uses {' or '.join(want).lower()}."
    elif change.cheaper:
        days = [max(meals, key=cost)["day"]]
    else:
        days = []
        unknown = [food for food in change.avoid_foods + change.want_foods if food]
        if unknown:
            reply = f"Your shops do not sell {' or '.join(unknown).lower()}, so it is not in your plan."

    duration = int((time.perf_counter() - started) * 1000)
    return {
        "replace_days": days,
        "avoid_foods": avoid_foods,
        "avoid_once": avoid_once,
        "want_foods": want,
        "make_cheaper": change.cheaper,
        "replaced_cost": round(min((cost(meal) for meal in meals if meal["day"] in days), default=0)),
        "assistant_response": reply,
        "ai_used": ai_used,
        "trace": [{
            "agent": "Plan Editor",
            "status": "completed",
            "summary": f"Replacing {len(days)} of {len(meals)} dinner(s)." if days else "No dinner needed changing.",
            "duration_ms": duration,
            "ai_used": ai_used,
        }],
    }
