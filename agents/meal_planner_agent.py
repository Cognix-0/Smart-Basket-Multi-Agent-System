import json
import random
import re
import time
from typing import Any, Dict

from pydantic import BaseModel, Field
from sqlalchemy.orm import selectinload

from ai_service import fast_model, generate_structured, planning_model
from agents.recipe_search import closest_recipes
from agents.tools import cheapest_prices, foods_in, with_all_fish
from database import IS_POSTGRES
from models import Product, Recipe, RecipeItem


class PlannedIngredient(BaseModel):
    product_name: str
    quantity: float


class PlannedMeal(BaseModel):
    day: int
    meal: str
    recipe: str
    description: str
    cooking_time_minutes: int
    ingredients: list[PlannedIngredient]


class MealPlanOutput(BaseModel):
    meal_plan: list[PlannedMeal]
    reasoning: str


STOP_WORDS = {
    "a", "an", "and", "for", "family", "of", "plan", "meal", "meals", "dinner",
    "days", "day", "with", "dinners", "s", "under", "budget", "lkr", "rs", "people", "please", "make", "me",
}


def _recipe_score(recipe: Recipe, query_tokens: set[str], preferences: list[str]) -> float:
    text = f"{recipe.name} {recipe.description} {recipe.meal_type}".lower()
    score = sum(3 if token in recipe.name.lower() else 1 for token in query_tokens if token in text)
    if any(pref in {"vegetarian", "vegan"} for pref in preferences):
        if any(meat in text for meat in ["chicken", "fish", "beef", "pork"]):
            return -100
        score += 2
    return score


def _slots(state: Dict[str, Any]) -> list[tuple[int, str]]:
    """Every (day, meal) to fill: the whole plan, or only the days being changed."""
    days = state.get("replace_days") or range(1, state.get("days", 1) + 1)
    return [(day, meal) for day in days for meal in state.get("meal_types", ["Dinner"])]


def _blocked_foods(state: Dict[str, Any]) -> set[str]:
    return with_all_fish({*state.get("avoid_foods", []), *state.get("avoid_once", [])})


def _find_recipes(recipes: list[Recipe], state: Dict[str, Any], prices: dict[str, float], limit: int = 10) -> list[Recipe]:
    """The R in RAG: drop refused foods, then best word match first, then cheapest."""
    blocked = _blocked_foods(state)
    words = set(re.findall(r"[a-z]+", state.get("user_request", "").lower())) - STOP_WORDS
    preferences = state.get("dietary_preferences", [])

    def cost(recipe):
        return sum(prices.get(item.product.name, 0) * item.quantity for item in recipe.items) / recipe.serving_count

    allowed = [recipe for recipe in recipes if not blocked & {item.product.name for item in recipe.items}]
    if not words and not state.get("critique"):
        # Nothing to match, as with the form: a random pick that fits the money, not the same cheap dinners every time.
        per_person = state.get("budget", 0) / state.get("family_size", 4) / len(_slots(state))
        random.shuffle(allowed)
        allowed.sort(key=lambda recipe: cost(recipe) > per_person)
        return allowed[:limit]
    allowed.sort(key=lambda recipe: (-_recipe_score(recipe, words, preferences), cost(recipe)))
    if words and allowed and IS_POSTGRES:
        try:
            return closest_recipes(state["user_request"], allowed, limit)
        except Exception as error:  # no AI: keep the word-match order
            print(f"[recipes] vector search failed: {error!r}")
    return allowed[:limit]


def _replaced_names(state: Dict[str, Any]) -> set[str]:
    return {meal["recipe"] for meal in state.get("current_meals", []) if meal["day"] in state["replace_days"]}


def _check_meal(meal: PlannedMeal, state: Dict[str, Any]) -> None:
    """Refuse an AI meal that breaks a rule, whatever the prompt told it."""
    used = {ingredient.product_name.casefold() for ingredient in meal.ingredients}
    blocked = _blocked_foods(state)
    if used & {food.casefold() for food in blocked} or foods_in(meal.recipe, blocked):
        raise ValueError(f"{meal.recipe} uses a food the family left out")
    wanted = {food.casefold() for food in state.get("want_foods", [])}
    if wanted and not used & wanted:
        raise ValueError(f"{meal.recipe} does not use a food the family asked for")
    if meal.recipe in _replaced_names(state):
        raise ValueError(f"{meal.recipe} is the dinner being replaced")
    if not used or any(ingredient.quantity <= 0 for ingredient in meal.ingredients):
        raise ValueError(f"{meal.recipe} has an empty ingredient")


def _fallback_plan(state: Dict[str, Any], recipes: list[Recipe]) -> list[dict[str, Any]]:
    request = state.get("user_request", "").lower()
    preferences = state.get("dietary_preferences", [])
    scale = state.get("family_size", 4) / 4
    templates = [
        ("Egg and Vegetable Fried Rice", "A quick fried rice with eggs and vegetables.", 35, [("Rice", .8), ("Egg", 6), ("Onion", .25), ("Carrot", .25), ("Beans", .25)]),
        ("Soya Meat Noodles", "Savory noodles with spiced soya meat and tomato.", 30, [("Noodles", 3), ("Soya Meat", 2), ("Onion", .2), ("Tomato", .25), ("Green Chili", .03)]),
        ("Dhal and Potato Curry Rice", "Rice with creamy dhal and potato curry.", 45, [("Rice", .8), ("Dhal", .4), ("Potato", .5), ("Coconut", 1), ("Curry Powder", 1)]),
        ("Chicken and Tomato Curry Rice", "A homestyle chicken curry served with rice.", 55, [("Rice", .8), ("Chicken", .8), ("Onion", .25), ("Tomato", .3), ("Curry Powder", 1)]),
        ("Vegetable Egg Noodles", "Noodles tossed with egg, carrot, and beans.", 25, [("Noodles", 3), ("Egg", 4), ("Carrot", .3), ("Beans", .3), ("Onion", .2)]),
        ("Soya Dhal Rice Bowl", "A protein-rich bowl with soya, dhal, and coconut.", 40, [("Rice", .8), ("Soya Meat", 2), ("Dhal", .3), ("Coconut", 1), ("Tomato", .2)]),
        ("Tomato Egg Curry with Rice", "Egg curry with tomato, onion, and rice.", 40, [("Rice", .8), ("Egg", 6), ("Tomato", .4), ("Onion", .2), ("Curry Powder", 1)]),
        ("Potato, Beans and Coconut Rice", "A mild vegetable curry plate with rice.", 40, [("Rice", .8), ("Potato", .45), ("Beans", .3), ("Coconut", 1), ("Green Chili", .03)]),
    ]
    if any(pref in {"vegetarian", "vegan"} for pref in preferences):
        templates = [template for template in templates if not any(name == "Chicken" for name, _ in template[3])]
    if "vegan" in preferences:
        templates = [template for template in templates if not any(name == "Egg" for name, _ in template[3])]
    blocked = _blocked_foods(state)
    wanted = set(state.get("want_foods", []))
    replaced = _replaced_names(state)
    templates = [
        template for template in templates
        if not any(name in blocked for name, _ in template[3])
        and (not wanted or any(name in wanted for name, _ in template[3]))
        and template[0] not in replaced
    ]
    if not templates:
        return []
    if "chicken" in request:
        templates.sort(key=lambda template: not any(name == "Chicken" for name, _ in template[3]))
    elif "egg" in request:
        templates.sort(key=lambda template: not any(name == "Egg" for name, _ in template[3]))

    # On a Critic-driven revision, drop the templates that use the products
    # which blew the budget, so the offline path also produces a cheaper plan
    # instead of repeating the rejected one.
    avoid = set(state.get("avoid_products", []))
    if avoid:
        cheaper = [
            template for template in templates
            if not any(name in avoid for name, _ in template[3])
        ]
        if cheaper:
            templates = cheaper
        # Shift the starting slot so a repeat pass cannot return the same order.
        attempt = state.get("attempts", 0)
        templates = templates[attempt % len(templates):] + templates[:attempt % len(templates)]

    kept = [meal["recipe"] for meal in state.get("current_meals", [])]
    templates.sort(key=lambda template: template[0] in kept)
    if state.get("make_cheaper"):
        prices = cheapest_prices(state["db"])

        def cost(template):
            return scale * sum(prices.get(name, 0) * quantity for name, quantity in template[3])

        # A low-cost dinner may be repeated, but not more than twice in one plan.
        templates = [
            template for template in templates
            if cost(template) < state["replaced_cost"] and kept.count(template[0]) < 2
        ]
        templates.sort(key=lambda template: (template[0] in kept, cost(template)))
        if not templates:
            return []

    plan = []
    for slot, (day, meal_type) in enumerate(_slots(state)):
        name, description, cooking_time, ingredients = templates[slot % len(templates)]
        plan.append({
            "day": day,
            "meal": meal_type,
            "recipe_id": None,
            "recipe": name,
            "description": description,
            "cooking_time_minutes": cooking_time,
            "ingredients": [
                {"product_name": product_name, "quantity": round(quantity * scale, 2)}
                for product_name, quantity in ingredients
            ],
            "source": "sql_fallback",
        })
    return plan


def plan_meals(state: Dict[str, Any]) -> Dict[str, Any]:
    started = time.perf_counter()
    db = state["db"]
    recipes = db.query(Recipe).options(selectinload(Recipe.items).joinedload(RecipeItem.product)).all()
    products = db.query(Product).order_by(Product.category, Product.name).all()
    if not recipes or not products:
        summary = "The SQL recipe or product catalog is empty."
        return {
            "error": summary,
            "trace": [{"agent": "Meal Planner", "status": "failed", "summary": summary, "duration_ms": 0, "ai_used": False}],
        }

    # Real prices let the first plan land near the budget, and blocked foods are never offered.
    prices = cheapest_prices(db)
    blocked = _blocked_foods(state)
    product_catalog = [
        {"name": product.name, "category": product.category, "unit": product.unit, "cheapest_price_lkr": prices[product.name]}
        for product in products
        if product.name in prices and product.name not in blocked
    ]
    found = _find_recipes(recipes, state, prices)
    people = state.get("family_size", 4)
    recipe_context = [
        {
            "name": recipe.name,
            "description": recipe.description,
            "ingredients_for_this_family": {
                item.product.name: round(item.quantity * people / recipe.serving_count, 2) for item in recipe.items
            },
        }
        for recipe in found
    ]
    slots = _slots(state)
    expected_slots = len(slots)
    replacing = state.get("replace_days")
    kept_meals = [meal for meal in state.get("current_meals", []) if replacing and meal["day"] not in replacing]
    meal_plan = []
    ai_used = False
    ai_errors = []
    used_model = None
    reasoning = ""

    # On a revision pass the Critic supplies a grounded instruction and the
    # products that blew the budget. Both go into the prompt so the planner
    # changes its answer instead of repeating it.
    critique = state.get("critique")
    avoid_products = state.get("avoid_products", [])
    attempt_number = state.get("attempts", 0) + 1

    payload: dict[str, Any] = {
        "user_request": state.get("user_request"),
        "family_size": state.get("family_size"),
        "days": expected_slots if replacing else state.get("days"),
        "meal_types_each_day": state.get("meal_types", ["Dinner"]),
        "budget_lkr": state.get("budget"),
        "shopping_mode": state.get("shopping_mode"),
        "dietary_preferences": state.get("dietary_preferences", []),
        "available_products": product_catalog,
        "family_recipes": recipe_context,
    }
    if replacing:
        payload["dinners_already_planned"] = [meal["recipe"] for meal in kept_meals]
        payload["dinners_to_replace"] = sorted(_replaced_names(state))
        payload["must_use_one_of"] = state.get("want_foods", [])
        payload["replacement_must_cost_less_than_lkr"] = state.get("replaced_cost") if state.get("make_cheaper") else None
    if critique:
        payload["revision_attempt"] = attempt_number
        payload["critic_instruction"] = critique
        payload["avoid_or_reduce_products"] = avoid_products
        payload["previous_total_lkr"] = (state.get("shopping_result") or {}).get("total_estimated_cost")
    request_payload = json.dumps(payload, indent=2)
    system_instruction = (
        "You are the Meal Planner Agent for a Sri Lankan household. Create exactly the requested number of "
        "meal slots, one for every requested meal type on every day. Generate varied, realistic meals rather "
        "than repeating the same recipe. Use each dinner in family_recipes at most once, with its amounts, then invent "
        "different dinners for the remaining slots. No two slots may have the same dinner. Every ingredient must use "
        "a product_name copied EXACTLY from available_products. Quantities must be the TOTAL required for the "
        "whole family for that meal and must use the product's catalog unit implicitly. Keep recipes affordable, "
        "respect dietary preferences, and never invent prices or vendors. Honor the full requested duration."
    )
    if critique:
        system_instruction += (
            " This is a REVISION. The previous plan was over budget. You MUST follow critic_instruction "
            "and materially reduce cost: avoid or cut back the products listed in avoid_or_reduce_products "
            "and choose cheaper catalog alternatives. Keep the same number of meal slots."
        )
    if replacing:
        system_instruction += (
            " The family is changing a saved plan. Create ONLY the replacement dinners, following user_request. "
            "They must be different dishes from dinners_already_planned and dinners_to_replace. If must_use_one_of "
            "is not empty, each one must use a product from it. If replacement_must_cost_less_than_lkr is set, "
            "use cheapest_price_lkr to keep each replacement clearly below that amount for the whole family."
        )
    candidate_models = list(dict.fromkeys([planning_model(), fast_model()]))
    for candidate_model in candidate_models:
        try:
            result = generate_structured(
                MealPlanOutput,
                request_payload,
                system_instruction=system_instruction,
                model=candidate_model,
                temperature=0.65,
                thinking_level="LOW",
                max_output_tokens=16384 if expected_slots > 14 else 8192,
            )
            candidate_plan = []
            for (day, meal_type), meal in zip(slots, result.meal_plan):
                _check_meal(meal, state)
                candidate_plan.append({
                    "day": day,
                    "meal": meal_type,
                    "recipe_id": None,
                    "recipe": meal.recipe,
                    "description": meal.description,
                    "cooking_time_minutes": meal.cooking_time_minutes,
                    "ingredients": [ingredient.model_dump() for ingredient in meal.ingredients],
                    "source": "gemini",
                })
            if len(candidate_plan) != expected_slots:
                raise ValueError(f"Gemini returned {len(candidate_plan)} of {expected_slots} requested meal slots")
            meal_plan = candidate_plan
            reasoning = result.reasoning
            ai_used = True
            used_model = candidate_model
            break
        except Exception as error:
            ai_errors.append(f"{candidate_model}: {error}")

    if not ai_used:
        meal_plan = _fallback_plan(state, recipes)
        reasoning = "A grounded SQL fallback plan was used because Gemini planning was unavailable."
    if not meal_plan:
        summary = "I could not find a cheaper dinner." if state.get("make_cheaper") else "I have no other dinner that fits what you asked for."
        return {
            "error": summary,
            "trace": [{"agent": "Meal Planner", "status": "failed", "summary": summary, "duration_ms": 0, "ai_used": False}],
        }
    changed = len(meal_plan)
    meal_plan = sorted(kept_meals + meal_plan, key=lambda meal: meal["day"])

    retrieved = [
        {"recipe_id": recipe.id, "name": recipe.name}
        for recipe in found
    ]
    duration = int((time.perf_counter() - started) * 1000)
    summary = (
        f"{'Gemini generated' if ai_used else 'SQL fallback generated'} {changed} varied meal slot(s) "
        f"for {state.get('days', 1)} day(s)."
    )
    if ai_errors and not ai_used:
        summary += f" Fallback reason: {ai_errors[-1][:180]}"
    elif ai_errors and ai_used:
        summary += f" Retried successfully with {used_model}."
    return {
        "meal_plan": meal_plan,
        "retrieved_recipes": retrieved,
        "meal_plan_reasoning": reasoning,
        "ai_used": ai_used or state.get("ai_used", False),
        "ai_model": used_model if ai_used else state.get("ai_model"),
        "planner_ai_used": ai_used,
        "planner_model": used_model,
        "trace": [{"agent": "Meal Planner", "status": "completed", "summary": summary, "duration_ms": duration, "ai_used": ai_used}],
    }
