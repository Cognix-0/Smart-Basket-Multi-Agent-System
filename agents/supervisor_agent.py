import re
import time
from typing import Any, Dict, Literal

from pydantic import BaseModel, Field

from ai_service import fast_model, generate_structured
from agents.tools import FISH, cheapest_prices, refused_foods, with_all_fish


NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11,
    "twelve": 12, "thirteen": 13, "fourteen": 14,
}

PLAN_TERMS = {
    "plan", "meal", "meals", "dinner", "dinners", "lunch", "breakfast",
    "grocery", "groceries", "basket", "shopping", "budget",
}


def _normalize_common_typos(text: str) -> str:
    replacements = {
        r"\bbidget\b": "budget",
        r"\bbudjet\b": "budget",
        r"\bfro\b": "for",
        r"\binder\b": "under",
        r"\bpepole\b": "people",
        r"\brecipy\b": "recipe",
    }
    normalized = text
    for pattern, replacement in replacements.items():
        normalized = re.sub(pattern, replacement, normalized)
    return re.sub(r"\b(\d+)[a-z]\s+people\b", r"\1 people", normalized)


class RequestUnderstanding(BaseModel):
    intent: Literal["greeting", "planning", "conversation"]
    budget: float | None = None
    family_size: int | None = None
    days: int | None = None
    shopping_mode: Literal["cheapest", "balanced", "convenient"] | None = None
    dietary_preferences: list[str] = Field(default_factory=list)
    meal_types: list[Literal["Breakfast", "Lunch", "Dinner"]] = Field(default_factory=list)
    avoid_foods: list[str] = Field(default_factory=list)
    reasoning: str


def _number_value(value: str) -> int | None:
    if value.isdigit():
        return int(value)
    return NUMBER_WORDS.get(value.lower())


def _duration_from_text(text: str) -> int | None:
    match = re.search(r"\b(\d+|one|two|three|four)\s+weeks?\b", text)
    if match:
        return min((_number_value(match.group(1)) or 1) * 7, 28)
    if re.search(r"\b(?:a|one|next|this)\s+week\b|\bweekly\b", text):
        return 7
    match = re.search(
        r"\b(\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen)"
        r"(?:\s+[a-z]+){0,2}\s+(?:days?|dinners|meals)\b",
        text,
    )
    return _number_value(match.group(1)) if match else None


def _heuristic_understanding(state: Dict[str, Any]) -> RequestUnderstanding:
    request = state.get("user_request", "").strip()
    lowered = _normalize_common_typos(request.lower())
    words = set(re.findall(r"[a-z]+", lowered))
    greeting = bool(re.fullmatch(
        r"\s*(?:hi|hello|heloo|hey|hiya|yo|good\s+(?:morning|afternoon|evening))"
        r"(?:\s+(?:mate|bro|there|friend|smartbasket))?[!.?\s]*",
        lowered,
    ))
    personal_or_recipe = bool(
        re.search(r"\b(?:i am|i'm|my name is|call me)\s+[a-z]|what(?:'s|s| is) my name|who am i|recipe\s+for|how (?:do i|to) cook", lowered)
    )
    intent = "greeting" if greeting else ("conversation" if personal_or_recipe else ("planning" if words.intersection(PLAN_TERMS) else "conversation"))

    budget_match = re.search(r"(?:budget|lkr|rs\.?|rupees?)\s*(?:of|is|under|below)?\s*[:=]?\s*(\d[\d,]*)", lowered)
    budget_match = budget_match or re.search(r"(?:under|below|max(?:imum)?)\s*(?:lkr|rs\.?)?\s*(\d[\d,]*)", lowered)
    budget_match = budget_match or re.search(r"(\d[\d,]*)\s*(?:lkr|rupees?)", lowered)
    # A bare four or five digit number can only be money.
    budget_match = budget_match or re.search(r"\b(\d{1,2},\d{3}|\d{4,5})\b", lowered)
    budget = float(budget_match.group(1).replace(",", "")) if budget_match else None

    family_match = re.search(r"family\s+of\s+(\d+)|for\s+(\d+)\s+(?:people|persons|adults)|\b(\d+)\s+(?:people|persons?|members)|for\s+(\d{1,2})\b(?!\s*(?:days?|dinners?|meals?|weeks?|rs|rupees|lkr))", lowered)
    family_size = next((int(value) for value in family_match.groups() if value), None) if family_match else None
    days = _duration_from_text(lowered)

    if any(term in lowered for term in ["cheapest", "cheap", "save money", "tight budget", "budget mode"]) or "budget" in words:
        mode = "cheapest"
    elif any(term in lowered for term in ["convenient", "quick", "one shop", "single store", "nearby"]):
        mode = "convenient"
    else:
        mode = None

    diet = []
    if re.search(r"\b(?:vegetarian|veggie|veg)\b|no meat", lowered):
        diet.append("vegetarian")
    if "vegan" in lowered:
        diet.append("vegan")

    meal_types = [meal for meal in ["Breakfast", "Lunch", "Dinner"] if meal.lower() in lowered]
    return RequestUnderstanding(
        intent=intent,
        budget=budget,
        family_size=family_size,
        days=days,
        shopping_mode=mode,
        dietary_preferences=diet,
        meal_types=meal_types,
        reasoning="Offline intent and constraint parser used.",
    )


def _avoid_foods(request: str, understanding, catalog: list[str]) -> list[str]:
    """Foods to block in code. The rules also run, in case the AI misses one."""
    named = {food.casefold() for food in understanding.avoid_foods + refused_foods(request, catalog)}
    diet = " ".join(understanding.dietary_preferences).lower()
    if "vegetarian" in diet or "vegan" in diet:
        named |= {food.casefold() for food in {"Chicken", *FISH}}
    if "vegan" in diet:
        named |= {"egg", "cheese"}
    refused = with_all_fish(food for food in catalog if food.casefold() in named)
    return [food for food in catalog if food in refused]


# What the plan screen accepts. Anything else counts as missing, so it is asked for.
ANSWER_LIMITS = {"people": (1, 20), "days": (1, 7), "budget": (500, 50000)}


def _found_answers(understanding) -> Dict[str, Any]:
    found = {
        "people": understanding.family_size,
        "days": understanding.days,
        "budget": understanding.budget,
    }
    return {
        key: value for key, value in found.items()
        if value and ANSWER_LIMITS[key][0] <= value <= ANSWER_LIMITS[key][1]
    }


def run_supervisor(state: Dict[str, Any]) -> Dict[str, Any]:
    started = time.perf_counter()
    request = state.get("user_request", "").strip()
    heuristic = _heuristic_understanding(state)
    understanding = heuristic
    ai_used = False
    ai_error = None
    catalog = sorted(cheapest_prices(state["db"])) if state.get("db") else []

    lowered = _normalize_common_typos(request.lower())
    deterministic_conversation = bool(
        re.search(r"\b(?:i am|i'm|my name is|call me)\s+[a-z]|what(?:'s|s| is) my name|who am i|recip(?:e|y)\s+for|how (?:do i|to) cook", lowered)
    )
    if state.get("ask_missing") or (heuristic.intent != "greeting" and not deterministic_conversation):
        try:
            understanding = generate_structured(
                RequestUnderstanding,
                f"User message: {request}",
                system_instruction=(
                    "You route messages for a Sri Lankan grocery assistant. Classify as planning only when the user "
                    "actually asks to plan meals, recipes, groceries, or a shopping basket. Greetings and social messages "
                    "are greeting. Questions, help requests, vendor questions, and all other messages are conversation. "
                    "Extract explicit constraints only. Convert any duration in weeks or number of dinners/meals (for "
                    "example, five dinners is 5 days) to days, supporting up to 28 days. "
                    "Use convenient for one-store/quick requests, cheapest for cost-first requests, otherwise balanced. "
                    "The message may be in English, Sinhala, or Singlish. List foods the family will not eat in "
                    f"avoid_foods, using these exact names where they fit: {', '.join(catalog)}."
                ),
                model=fast_model(),
                temperature=0,
                thinking_level="MINIMAL",
            )
            ai_used = True
        except Exception as error:
            ai_error = str(error)

    avoid_foods = _avoid_foods(request, understanding, catalog)
    if state.get("ask_missing"):
        answers = _found_answers(understanding)
        missing = [key for key in ANSWER_LIMITS if key not in answers]
        if missing:
            duration = int((time.perf_counter() - started) * 1000)
            return {
                "intent": "ask",
                "answers": answers,
                "missing": missing,
                "avoid_foods": avoid_foods,
                "trace": [{"agent": "Supervisor", "status": "completed", "summary": f"Asking for: {', '.join(missing)}.", "duration_ms": duration, "ai_used": ai_used}],
            }
        understanding.intent = "planning"

    # If the AI failed, understanding is already the rules' answer. If it worked, its blanks are real blanks.
    budget = understanding.budget or state.get("budget") or 5000.0
    family_size = understanding.family_size or state.get("family_size") or 4
    days = understanding.days or state.get("days") or 1
    mode = understanding.shopping_mode or heuristic.shopping_mode or state.get("shopping_mode") or "balanced"
    days = max(1, min(int(days), 28))
    meal_types = understanding.meal_types or ["Dinner"]
    duration = int((time.perf_counter() - started) * 1000)
    summary = (
        f"Intent: {understanding.intent}. Parsed {family_size} people, {days} day(s), "
        f"Rs. {budget:,.0f}, {mode} mode."
    )
    if ai_error:
        summary += " AI routing was unavailable, so the validated offline parser was used."

    return {
        "intent": understanding.intent,
        "budget": budget,
        "family_size": family_size,
        "days": days,
        "shopping_mode": mode,
        "dietary_preferences": understanding.dietary_preferences,
        "meal_types": ["Dinner"] if state.get("ask_missing") else meal_types,
        "avoid_foods": avoid_foods,
        "city": (state.get("city") or "Galle").strip(),
        "reasoning": understanding.reasoning,
        "ai_used": ai_used,
        "ai_model": fast_model() if ai_used else None,
        "trace": [{"agent": "Supervisor", "status": "completed", "summary": summary, "duration_ms": duration, "ai_used": ai_used}],
    }
