import json
import re
import time
from typing import Any, Dict

from ai_service import fast_model, generate_text
from models import Recipe


NON_NAMES = {
    "a", "an", "the", "student", "engineering", "engineer", "hungry", "tired",
    "happy", "sad", "vegetarian", "vegan", "looking", "trying", "from",
}


def _is_plausible_name(name: str | None) -> bool:
    if not name:
        return False
    words = {word.casefold() for word in name.split()}
    return len(words) <= 3 and not words.intersection(NON_NAMES)


def _extract_name(text: str) -> str | None:
    explicit = re.search(
        r"\b(?:my name is|call me)\s+([a-z][a-z' -]{0,30}?)(?:[.!?,]|$)",
        text,
        re.IGNORECASE,
    )
    casual = re.search(
        r"\b(?:i am|i'm)\s+([a-z][a-z'-]{1,30})(?:[.!?,]|$)",
        text,
        re.IGNORECASE,
    )
    match = explicit or casual
    name = " ".join(part.capitalize() for part in match.group(1).strip().split()) if match else None
    return name if _is_plausible_name(name) else None


def _extract_occupation(text: str) -> str | None:
    match = re.search(
        r"\b(?:i am|i'm)\s+(?:an?\s+)?([a-z][a-z -]{1,40}(?:student|engineer|developer|teacher|doctor|designer))\b",
        text,
        re.IGNORECASE,
    )
    return match.group(1).strip().lower() if match else None


def _remembered_name(state: Dict[str, Any]) -> str | None:
    remembered = state.get("memory", {}).get("name")
    if _is_plausible_name(remembered):
        return remembered
    for item in reversed(state.get("conversation_history", [])):
        if item.get("role") == "user":
            found = _extract_name(item.get("content", ""))
            if found:
                return found
    return None


def _recipe_response(state: Dict[str, Any]) -> str | None:
    request = state.get("user_request", "")
    lowered = request.lower()
    if not re.search(r"recip(?:e|y)|how (?:do i|to) cook|cooking steps", lowered):
        return None

    recipes = state["db"].query(Recipe).all()
    query_tokens = set(re.findall(r"[a-z]+", lowered)) - {
        "give", "show", "tell", "recipe", "recipy", "for", "the", "and", "with",
        "how", "cook", "cooking", "steps", "please", "me", "to", "do", "i",
    }
    ranked = sorted(
        recipes,
        key=lambda recipe: len(query_tokens.intersection(set(re.findall(r"[a-z]+", recipe.name.lower())))),
        reverse=True,
    )
    recipe = ranked[0] if ranked else None
    if not recipe or not query_tokens.intersection(set(re.findall(r"[a-z]+", recipe.name.lower()))):
        return None

    ingredients = [f"- {item.product.name}: {item.quantity:g} {item.unit}" for item in recipe.items]
    steps = [
        f"{index}. {step.instruction}"
        for index, step in enumerate(sorted(recipe.steps, key=lambda value: value.step_number), start=1)
    ]
    return (
        f"Here's the stored recipe for {recipe.name} ({recipe.serving_count} servings).\n\n"
        "Ingredients:\n" + "\n".join(ingredients) + "\n\nSteps:\n" + "\n".join(steps)
    )


def respond_conversationally(state: Dict[str, Any]) -> Dict[str, Any]:
    started = time.perf_counter()
    request = state.get("user_request", "").strip()
    lowered = request.lower()
    intent = state.get("intent", "conversation")
    ai_used = False
    ai_error = None
    memory_updates = {}

    introduced_name = _extract_name(request)
    introduced_occupation = _extract_occupation(request)
    remembered_name = _remembered_name(state)
    recipe_response = _recipe_response(state)

    if introduced_name:
        memory_updates["name"] = introduced_name
        response = f"Nice to meet you, {introduced_name}! I'll remember your name next time too. What would you like help with?"
    elif introduced_occupation:
        memory_updates["occupation"] = introduced_occupation
        prefix = remembered_name or "thanks for telling me"
        response = f"Got it, {prefix} - you're an {introduced_occupation}. I'll remember that for next time."
    elif re.search(r"\bwhat(?:'s|s| is) my name\b|\bwho am i\b|\bdo you (?:know|remember) my name\b", lowered):
        response = (
            f"Your name is {remembered_name}."
            if remembered_name
            else "You haven't told me your name in this chat yet. What should I call you?"
        )
        if remembered_name and state.get("memory", {}).get("name") != remembered_name:
            memory_updates["name"] = remembered_name
    elif recipe_response:
        response = recipe_response
    elif intent == "greeting":
        greeting_name = f", {remembered_name}" if remembered_name else ""
        response = (
            f"Hi{greeting_name}! I'm SmartBasket AI. I can plan meals for days or weeks, compare current vendor "
            "prices, include travel cost, and build a split shopping list. What would you like to plan?"
        )
    else:
        history = state.get("conversation_history", [])[-10:]
        history_text = "\n".join(f"{item['role']}: {item['content']}" for item in history)
        try:
            response = generate_text(
                f"Known session facts: {json.dumps(state.get('memory', {}))}\n"
                f"Recent conversation:\n{history_text}\n\nCurrent user message: {request}",
                system_instruction=(
                    "You are SmartBasket AI, a warm and practical Sri Lankan grocery assistant. Answer the user's "
                    "message directly and conversationally, using known session facts and recent history. For recipe "
                    "requests outside the SQL catalog, provide a useful complete recipe from culinary knowledge. The "
                    "workflow uses a Supervisor, Gemini Meal Planner, Ingredient Parser, Basket Optimizer, Vendor "
                    "Recommender, and Response Composer coordinated by LangGraph. Do not fabricate live prices, vendors, "
                    "database records, or a completed shopping plan. Keep ordinary answers under 180 words."
                ),
                model=fast_model(),
            )
            ai_used = True
        except Exception as error:
            ai_error = f"{type(error).__name__}: {str(error)[:180]}"
            response = (
                "I couldn't reach either Gemini model just now. I can still answer stored recipes, remember chat facts, "
                "and build a grounded budget plan with the offline workflow."
            )

    duration = int((time.perf_counter() - started) * 1000)
    return {
        "assistant_response": response,
        "memory_updates": memory_updates,
        "ai_used": ai_used or state.get("ai_used", False),
        "ai_model": fast_model() if ai_used else state.get("ai_model"),
        "trace": [{
            "agent": "Conversation Agent",
            "status": "completed",
            "summary": (
                "Answered conversationally without creating an unwanted meal plan."
                if not ai_error
                else f"Conversation fallback used after Gemini error: {ai_error}"
            ),
            "duration_ms": duration,
            "ai_used": ai_used,
        }],
    }
