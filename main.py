import json
from pathlib import Path
from uuid import uuid4

from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from datetime import datetime
from typing import Literal, Optional

from fastapi import FastAPI, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from database import Base, engine, ensure_schema, get_db
from models import (
    AgentRun,
    ChatMessage,
    ChatSession,
    ConversationMemory,
    ImportRun,
    Price,
    PriceHistory,
    Product,
    Recipe,
    Shop,
    UserMemory,
)
from planner import create_grocery_plan
from plans import router as plans_router
from ai_service import ai_is_configured, fast_model, planning_model
from graph.workflow import grocery_workflow
from morning_price_bot import import_price_csv
from security import (
    CHAT_RATE_LIMIT,
    MAX_MESSAGE_CHARS,
    WRITE_RATE_LIMIT,
    enforce_rate_limit,
    new_owner_token,
    require_admin,
    require_owner_token,
)


BASE_DIR = Path(__file__).resolve().parent
DEMO_FEED_DIR = BASE_DIR / "data" / "demo_feeds"
WEB_DIR = BASE_DIR / "web" / "dist"

Base.metadata.create_all(bind=engine)
ensure_schema()

app = FastAPI(
    title="SathiMalla",
    description="Family grocery planner for Sri Lanka",
    version="1.0.0"
)
app.include_router(plans_router)
# The React app, built by `npm run build` in web/. check_dir lets the API and tests run without it.
app.mount("/assets", StaticFiles(directory=WEB_DIR / "assets", check_dir=False), name="assets")

@app.get("/app")
def open_frontend():
    return FileResponse(BASE_DIR / "frontend" / "index.html")

class PriceUpdateRequest(BaseModel):
    shop_id: int
    product_id: int
    price_per_unit: float = Field(gt=0)
    available: bool = True


def choose_recipe_by_dinner_idea(db: Session, dinner_idea: str):
    """
    Selects the best matching recipe from the recipe database.
    This is simple keyword matching for MVP.
    Later we can improve this using embeddings/RAG.
    """

    idea = dinner_idea.lower().strip()
    recipes = db.query(Recipe).all()

    if not recipes:
        return None, "No recipes found in database."

    if "chicken" in idea:
        recipe = db.query(Recipe).filter(Recipe.name.ilike("%chicken%")).first()
        if recipe:
            return recipe, "Selected because the dinner idea contains 'chicken'."

    if "egg" in idea or "fried rice" in idea:
        recipe = db.query(Recipe).filter(Recipe.name.ilike("%egg%")).first()
        if recipe:
            return recipe, "Selected because the dinner idea matches egg/fried rice."

    if "soya" in idea or "vegetarian" in idea or "veg" in idea:
        recipe = db.query(Recipe).filter(Recipe.name.ilike("%soya%")).first()
        if recipe:
            return recipe, "Selected because the dinner idea matches soya/vegetarian."

    idea_words = set(idea.split())

    best_recipe = recipes[0]
    best_score = 0

    for recipe in recipes:
        recipe_text = f"{recipe.name} {recipe.description} {recipe.meal_type}".lower()
        score = 0

        for word in idea_words:
            if word in recipe_text:
                score += 1

        if score > best_score:
            best_score = score
            best_recipe = recipe

    if best_score > 0:
        return best_recipe, "Selected using keyword matching from the recipe database."

    return best_recipe, "No exact match found, so the system selected a default available recipe."


@app.get("/")
def home():
    built = WEB_DIR / "index.html"
    return FileResponse(built if built.exists() else BASE_DIR / "frontend" / "index.html")


@app.get("/api/health")
def health(db: Session = Depends(get_db)):
    return {
        "status": "healthy",
        "service": "SmartBasket AI",
        "workflow": [
            "Supervisor",
            "Meal Planner",
            "Ingredient Parser",
            "Basket Optimizer",
            "Vendor Recommender",
            "Response Composer",
        ],
        "vendors": db.query(Shop).count(),
        "products": db.query(Product).count(),
        "llm": {
            "provider": "Google Gemini",
            "configured": ai_is_configured(),
            "conversation_model": fast_model(),
            "planning_model": planning_model(),
        },
    }


@app.get("/shops")
def get_shops(db: Session = Depends(get_db)):
    shops = db.query(Shop).all()

    return [
        {
            "id": shop.id,
            "name": shop.name,
            "shop_type": shop.shop_type,
            "city": shop.city,
            "latitude": shop.latitude,
            "longitude": shop.longitude
        }
        for shop in shops
    ]


@app.get("/products")
def get_products(db: Session = Depends(get_db)):
    products = db.query(Product).all()

    return [
        {
            "id": product.id,
            "name": product.name,
            "category": product.category,
            "unit": product.unit
        }
        for product in products
    ]


@app.get("/prices")
def get_prices(
    shop_id: Optional[int] = Query(None, description="Filter by shop ID"),
    product_id: Optional[int] = Query(None, description="Filter by product ID"),
    db: Session = Depends(get_db)
):
    query = db.query(Price)

    if shop_id is not None:
        query = query.filter(Price.shop_id == shop_id)

    if product_id is not None:
        query = query.filter(Price.product_id == product_id)

    prices = query.all()

    return [
        {
            "id": price.id,
            "shop_id": price.shop_id,
            "shop_name": price.shop.name,
            "product_id": price.product_id,
            "product_name": price.product.name,
            "price_per_unit": price.price_per_unit,
            "unit": price.product.unit,
            "source": price.source,
            "available": price.available,
            "updated_at": price.updated_at
        }
        for price in prices
    ]


@app.get("/recipes")
def get_recipes(db: Session = Depends(get_db)):
    recipes = db.query(Recipe).all()

    return [
        {
            "id": recipe.id,
            "name": recipe.name,
            "meal_type": recipe.meal_type,
            "serving_count": recipe.serving_count,
            "difficulty": recipe.difficulty,
            "cooking_time_minutes": recipe.cooking_time_minutes,
            "description": recipe.description
        }
        for recipe in recipes
    ]


@app.post("/shop-owner/update-price")
def update_shop_owner_price(
    request: PriceUpdateRequest,
    http_request: Request,
    db: Session = Depends(get_db),
    _admin: str = Depends(require_admin),
):
    enforce_rate_limit(http_request, None, WRITE_RATE_LIMIT)
    shop = db.query(Shop).filter(Shop.id == request.shop_id).first()

    if not shop:
        return {
            "error": "Shop not found"
        }

    product = db.query(Product).filter(Product.id == request.product_id).first()

    if not product:
        return {
            "error": "Product not found"
        }

    existing_price = db.query(Price).filter(
        Price.shop_id == request.shop_id,
        Price.product_id == request.product_id
    ).first()

    if existing_price:
        old_price = existing_price.price_per_unit
        existing_price.price_per_unit = request.price_per_unit
        existing_price.available = request.available
        existing_price.source = "shop_owner"
        existing_price.updated_at = datetime.utcnow()

        db.add(PriceHistory(
            price_id=existing_price.id,
            shop_id=shop.id,
            product_id=product.id,
            old_price=old_price,
            new_price=request.price_per_unit,
            source="shop_owner",
        ))
        db.commit()
        db.refresh(existing_price)

        return {
            "message": "Price updated successfully",
            "action": "updated_existing_price",
            "shop": shop.name,
            "product": product.name,
            "new_price_per_unit": existing_price.price_per_unit,
            "unit": product.unit,
            "available": existing_price.available,
            "source": existing_price.source,
            "updated_at": existing_price.updated_at
        }

    new_price = Price(
        shop_id=request.shop_id,
        product_id=request.product_id,
        price_per_unit=request.price_per_unit,
        available=request.available,
        source="shop_owner",
        updated_at=datetime.utcnow()
    )

    db.add(new_price)
    db.flush()
    db.add(PriceHistory(
        price_id=new_price.id,
        shop_id=shop.id,
        product_id=product.id,
        old_price=None,
        new_price=request.price_per_unit,
        source="shop_owner",
    ))
    db.commit()
    db.refresh(new_price)

    return {
        "message": "Price added successfully",
        "action": "created_new_price",
        "shop": shop.name,
        "product": product.name,
        "new_price_per_unit": new_price.price_per_unit,
        "unit": product.unit,
        "available": new_price.available,
        "source": new_price.source,
        "updated_at": new_price.updated_at
    }


@app.get("/dinner-plan")
def get_dinner_plan_by_idea(
    dinner_idea: str = Query("chicken dinner", description="User dinner idea"),
    people_count: int = Query(4, description="Number of people"),
    budget: float = Query(5000, description="User budget in LKR"),
    mode: str = Query("balanced", description="cheapest / convenient / balanced"),
    city: str = Query("Galle", description="User city"),
    user_lat: Optional[float] = Query(None, description="User latitude"),
    user_lng: Optional[float] = Query(None, description="User longitude"),
    db: Session = Depends(get_db)
):
    selected_recipe, selection_reason = choose_recipe_by_dinner_idea(
        db=db,
        dinner_idea=dinner_idea
    )

    if not selected_recipe:
        return {
            "error": "No recipe found"
        }

    plan_data = create_grocery_plan(
        db=db,
        recipe_id=selected_recipe.id,
        people_count=people_count,
        budget=budget,
        mode=mode,
        city=city,
        user_lat=user_lat,
        user_lng=user_lng
    )

    if "error" in plan_data:
        return plan_data

    plan_data["dinner_idea"] = dinner_idea
    plan_data["selected_recipe_id"] = selected_recipe.id
    plan_data["recipe_selection_reason"] = selection_reason

    return plan_data


@app.get("/plan")
def get_grocery_plan(
    recipe_id: int = Query(1, description="Recipe ID from /recipes"),
    people_count: int = Query(4, description="Number of people"),
    budget: float = Query(5000, description="User budget in LKR"),
    mode: str = Query("balanced", description="cheapest / convenient / balanced"),
    city: str = Query("Galle", description="User city"),
    user_lat: Optional[float] = Query(None, description="User latitude"),
    user_lng: Optional[float] = Query(None, description="User longitude"),
    db: Session = Depends(get_db)
):
    result = create_grocery_plan(
        db=db,
        recipe_id=recipe_id,
        people_count=people_count,
        budget=budget,
        mode=mode,
        city=city,
        user_lat=user_lat,
        user_lng=user_lng
    )

    return result


class ChatRequest(BaseModel):
    message: str
    session_id: Optional[str] = None
    budget: Optional[float] = None
    family_size: Optional[int] = None
    days: Optional[int] = None
    mode: Optional[str] = None
    city: str = Field(default="Galle", max_length=80)
    user_lat: Optional[float] = None
    user_lng: Optional[float] = None


class VendorCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    shop_type: Literal["local_shop", "pola", "supermarket"] = "local_shop"
    city: str = "Galle"
    latitude: Optional[float] = Field(default=None, ge=-90, le=90)
    longitude: Optional[float] = Field(default=None, ge=-180, le=180)


class ScraperRunRequest(BaseModel):
    filename: str


def _message_payload(message):
    if not message.payload_json:
        return None
    try:
        return json.loads(message.payload_json)
    except json.JSONDecodeError:
        return None


@app.post("/api/chat")
def chat(
    request: ChatRequest,
    http_request: Request,
    db: Session = Depends(get_db),
    owner_token: str = Depends(require_owner_token),
):
    enforce_rate_limit(http_request, owner_token, CHAT_RATE_LIMIT)
    prompt = request.message.strip()
    if not prompt:
        raise HTTPException(status_code=422, detail="Message cannot be empty")
    if len(prompt) > MAX_MESSAGE_CHARS:
        raise HTTPException(
            status_code=422,
            detail=f"Message is too long (limit {MAX_MESSAGE_CHARS} characters).",
        )

    session = None
    if request.session_id:
        session = db.query(ChatSession).filter(
            ChatSession.id == request.session_id,
            ChatSession.owner_token == owner_token,
        ).first()
        if not session:
            # Either the session does not exist or it belongs to someone else.
            # Do not distinguish the two, and never silently write into it.
            raise HTTPException(status_code=404, detail="Chat not found")
    if not session:
        session = ChatSession(
            id=str(uuid4()),
            owner_token=owner_token,
            title=prompt[:58] + ("..." if len(prompt) > 58 else ""),
            city=request.city,
        )
        db.add(session)
        db.flush()

    conversation_history = [
        {"role": message.role, "content": message.content}
        for message in session.messages[-8:]
    ]
    memory_row = db.query(ConversationMemory).filter(ConversationMemory.session_id == session.id).first()
    try:
        conversation_memory = json.loads(memory_row.facts_json) if memory_row else {}
    except json.JSONDecodeError:
        conversation_memory = {}

    # Long-term facts for this browser, so a brand new chat still knows the
    # returning visitor. Session facts win on conflict.
    user_memory_row = db.query(UserMemory).filter(UserMemory.owner_token == owner_token).first()
    try:
        long_term_memory = json.loads(user_memory_row.facts_json) if user_memory_row else {}
    except json.JSONDecodeError:
        long_term_memory = {}
    conversation_memory = {**long_term_memory, **conversation_memory}
    db.add(ChatMessage(session_id=session.id, role="user", content=prompt))
    state = {
        "user_request": prompt,
        "city": request.city,
        "user_lat": request.user_lat,
        "user_lng": request.user_lng,
        "db": db,
        "trace": [],
        "conversation_history": conversation_history,
        "memory": conversation_memory,
    }
    if request.budget is not None:
        state["budget"] = request.budget
    if request.family_size is not None:
        state["family_size"] = request.family_size
    if request.days is not None:
        state["days"] = request.days
    if request.mode:
        state["shopping_mode"] = request.mode

    try:
        result = grocery_workflow.invoke(state)
    except Exception as error:
        db.rollback()
        # Log server-side; never return internal exception text to the client.
        print(f"[chat] workflow failed for session {session.id}: {error!r}")
        raise HTTPException(
            status_code=500,
            detail="The agent workflow failed. Please try again.",
        ) from error

    payload = {
        "plan": result.get("shopping_result"),
        "trace": result.get("trace", []),
        "retrieved_recipes": result.get("retrieved_recipes", []),
        "intent": result.get("intent"),
        "ai_used": result.get("ai_used", False),
        "ai_model": result.get("ai_model"),
        "planner_ai_used": result.get("planner_ai_used", False),
        "planner_model": result.get("planner_model"),
        "revisions": result.get("attempts", 0),
        "tool_calls": result.get("tool_calls", []),
    }
    assistant_text = result.get("assistant_response", "The workflow finished without a response.")
    db.add(ChatMessage(
        session_id=session.id,
        role="assistant",
        content=assistant_text,
        payload_json=json.dumps(payload, default=str),
    ))
    session.city = request.city
    session.updated_at = datetime.utcnow()

    memory_updates = result.get("memory_updates", {})
    if memory_updates:
        conversation_memory.update(memory_updates)
        if memory_row:
            memory_row.facts_json = json.dumps(conversation_memory)
            memory_row.updated_at = datetime.utcnow()
        else:
            db.add(ConversationMemory(
                session_id=session.id,
                facts_json=json.dumps(conversation_memory),
            ))
        # Mirror into long-term memory keyed by owner token.
        long_term_memory.update(memory_updates)
        if user_memory_row:
            user_memory_row.facts_json = json.dumps(long_term_memory)
            user_memory_row.updated_at = datetime.utcnow()
        else:
            db.add(UserMemory(
                owner_token=owner_token,
                facts_json=json.dumps(long_term_memory),
            ))

    for event in result.get("trace", []):
        db.add(AgentRun(
            session_id=session.id,
            agent_name=event.get("agent", "Unknown Agent"),
            status=event.get("status", "completed"),
            summary=event.get("summary", "Completed"),
            duration_ms=event.get("duration_ms", 0),
        ))
    db.commit()

    return {
        "session_id": session.id,
        "message": assistant_text,
        **payload,
    }


@app.get("/api/chats")
def list_chats(
    db: Session = Depends(get_db),
    owner_token: str = Depends(require_owner_token),
):
    sessions = (
        db.query(ChatSession)
        .filter(ChatSession.owner_token == owner_token)
        .order_by(ChatSession.updated_at.desc())
        .limit(30)
        .all()
    )
    return [
        {
            "id": session.id,
            "title": session.title,
            "city": session.city,
            "created_at": session.created_at,
            "updated_at": session.updated_at,
            "message_count": len(session.messages),
        }
        for session in sessions
    ]


@app.get("/api/chats/{session_id}")
def get_chat(
    session_id: str,
    db: Session = Depends(get_db),
    owner_token: str = Depends(require_owner_token),
):
    session = db.query(ChatSession).filter(
        ChatSession.id == session_id,
        ChatSession.owner_token == owner_token,
    ).first()
    if not session:
        raise HTTPException(status_code=404, detail="Chat not found")
    return {
        "id": session.id,
        "title": session.title,
        "messages": [
            {
                "id": message.id,
                "role": message.role,
                "content": message.content,
                "payload": _message_payload(message),
                "created_at": message.created_at,
            }
            for message in session.messages
        ],
    }


@app.delete("/api/chats/{session_id}")
def delete_chat(
    session_id: str,
    db: Session = Depends(get_db),
    owner_token: str = Depends(require_owner_token),
):
    session = db.query(ChatSession).filter(
        ChatSession.id == session_id,
        ChatSession.owner_token == owner_token,
    ).first()
    if not session:
        raise HTTPException(status_code=404, detail="Chat not found")
    db.delete(session)
    db.commit()
    return {"message": "Chat deleted"}


@app.get("/api/memory")
def get_memory(
    db: Session = Depends(get_db),
    owner_token: str = Depends(require_owner_token),
):
    """What the agent remembers about this browser across sessions."""
    row = db.query(UserMemory).filter(UserMemory.owner_token == owner_token).first()
    try:
        facts = json.loads(row.facts_json) if row else {}
    except json.JSONDecodeError:
        facts = {}
    return {"facts": facts, "updated_at": row.updated_at if row else None}


@app.delete("/api/memory")
def forget_memory(
    db: Session = Depends(get_db),
    owner_token: str = Depends(require_owner_token),
):
    """Erase long-term memory for this browser. Chats are left untouched."""
    deleted = db.query(UserMemory).filter(UserMemory.owner_token == owner_token).delete()
    db.commit()
    return {"message": "Long-term memory cleared.", "removed": int(deleted)}


@app.post("/api/vendors", status_code=201)
def create_vendor(
    request: VendorCreateRequest,
    http_request: Request,
    db: Session = Depends(get_db),
    _admin: str = Depends(require_admin),
):
    enforce_rate_limit(http_request, None, WRITE_RATE_LIMIT)
    name = request.name.strip()
    city = request.city.strip()
    if not name:
        raise HTTPException(status_code=422, detail="Vendor name is required")
    existing = db.query(Shop).filter(Shop.name.ilike(name), Shop.city.ilike(city)).first()
    if existing:
        raise HTTPException(status_code=409, detail="This vendor already exists in the city")
    vendor = Shop(
        name=name,
        shop_type=request.shop_type,
        city=city,
        latitude=request.latitude,
        longitude=request.longitude,
    )
    db.add(vendor)
    db.commit()
    db.refresh(vendor)
    return {
        "id": vendor.id,
        "name": vendor.name,
        "shop_type": vendor.shop_type,
        "city": vendor.city,
        "latitude": vendor.latitude,
        "longitude": vendor.longitude,
        "message": "Vendor registered successfully",
    }


@app.get("/api/vendors/{vendor_id}/prices")
def get_vendor_prices(vendor_id: int, db: Session = Depends(get_db)):
    vendor = db.query(Shop).filter(Shop.id == vendor_id).first()
    if not vendor:
        raise HTTPException(status_code=404, detail="Vendor not found")
    prices = db.query(Price).filter(Price.shop_id == vendor_id).order_by(Price.updated_at.desc()).all()
    return {
        "vendor": {
            "id": vendor.id,
            "name": vendor.name,
            "shop_type": vendor.shop_type,
            "city": vendor.city,
        },
        "prices": [
            {
                "id": price.id,
                "product_id": price.product_id,
                "product_name": price.product.name,
                "unit": price.product.unit,
                "price_per_unit": price.price_per_unit,
                "available": price.available,
                "source": price.source,
                "updated_at": price.updated_at,
            }
            for price in prices
        ],
    }


@app.post("/api/prices")
def create_or_update_price(
    request: PriceUpdateRequest,
    http_request: Request,
    db: Session = Depends(get_db),
    _admin: str = Depends(require_admin),
):
    result = update_shop_owner_price(request, http_request, db, _admin)
    if result.get("error"):
        raise HTTPException(status_code=404, detail=result["error"])
    return result


@app.get("/api/price-history")
def price_history(limit: int = Query(20, ge=1, le=100), db: Session = Depends(get_db)):
    changes = db.query(PriceHistory).order_by(PriceHistory.changed_at.desc()).limit(limit).all()
    return [
        {
            "id": change.id,
            "shop_name": change.shop.name,
            "product_name": change.product.name,
            "old_price": change.old_price,
            "new_price": change.new_price,
            "source": change.source,
            "changed_at": change.changed_at,
        }
        for change in changes
    ]


@app.get("/api/scraper/feeds")
def list_demo_feeds():
    DEMO_FEED_DIR.mkdir(parents=True, exist_ok=True)
    return [
        {"filename": path.name, "size_bytes": path.stat().st_size}
        for path in sorted(DEMO_FEED_DIR.glob("*.csv"))
    ]


@app.post("/api/scraper/run")
def run_scraper(
    request: ScraperRunRequest,
    http_request: Request,
    db: Session = Depends(get_db),
    _admin: str = Depends(require_admin),
):
    enforce_rate_limit(http_request, None, WRITE_RATE_LIMIT)
    allowed_files = {path.name: path for path in DEMO_FEED_DIR.glob("*.csv")}
    path = allowed_files.get(Path(request.filename).name)
    if not path or request.filename != Path(request.filename).name:
        raise HTTPException(status_code=404, detail="Demo feed not found")
    try:
        return import_price_csv(path, source="scraper_agent", db=db)
    except Exception as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@app.get("/api/import-runs")
def list_import_runs(db: Session = Depends(get_db)):
    runs = db.query(ImportRun).order_by(ImportRun.created_at.desc()).limit(20).all()
    return [
        {
            "id": run.id,
            "filename": run.filename,
            "source_name": run.source_name,
            "status": run.status,
            "rows_seen": run.rows_seen,
            "prices_created": run.prices_created,
            "prices_updated": run.prices_updated,
            "errors": run.errors,
            "created_at": run.created_at,
        }
        for run in runs
    ]


@app.get("/api/agent-runs")
def list_agent_runs(
    limit: int = Query(30, ge=1, le=100),
    db: Session = Depends(get_db),
    owner_token: str = Depends(require_owner_token),
):
    runs = (
        db.query(AgentRun)
        .join(ChatSession, AgentRun.session_id == ChatSession.id)
        .filter(ChatSession.owner_token == owner_token)
        .order_by(AgentRun.created_at.desc())
        .limit(limit)
        .all()
    )
    return [
        {
            "id": run.id,
            "session_id": run.session_id,
            "agent_name": run.agent_name,
            "status": run.status,
            "summary": run.summary,
            "duration_ms": run.duration_ms,
            "created_at": run.created_at,
        }
        for run in runs
    ]


@app.get("/api/dashboard")
def dashboard(db: Session = Depends(get_db)):
    recent_prices = db.query(Price).order_by(Price.updated_at.desc()).limit(6).all()
    return {
        "stats": {
            "vendors": db.query(Shop).count(),
            "local_vendors": db.query(Shop).filter(Shop.shop_type == "local_shop").count(),
            "products": db.query(Product).count(),
            "active_prices": db.query(Price).filter(Price.available == True).count(),
            "plans_created": db.query(ChatSession).count(),
            "scraper_runs": db.query(ImportRun).count(),
        },
        "recent_prices": [
            {
                "shop_name": price.shop.name,
                "product_name": price.product.name,
                "price": price.price_per_unit,
                "unit": price.product.unit,
                "source": price.source,
                "updated_at": price.updated_at,
            }
            for price in recent_prices
        ],
    }
