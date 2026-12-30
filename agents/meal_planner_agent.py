import json
import random
import re
import time
from itertools import zip_longest
from typing import Any, Dict

from pydantic import BaseModel
from sqlalchemy.orm import selectinload

from ai_service import fast_model, generate_structured, planning_model
from agents.critic_agent import CLOSE_ENOUGH, MAX_ATTEMPTS
from agents.recipe_search import closest_recipes
from agents.tools import FISH, cheapest_prices, foods_in, with_all_fish
from database import IS_POSTGRES
from models import Recipe, RecipeItem


class PlannedMeal(BaseModel):
    day: int
    dishes: list[str]


class MealPlanOutput(BaseModel):
    meal_plan: list[PlannedMeal]
    reasoning: str


RICE_KG_PER_PERSON = 0.15
# How many of each kind Gemini may choose from. "Dinner" is complete by itself; the others go with rice.
CHOICES = {"Dinner": 8, "Protein": 8, "Gravy": 5, "Dry": 6, "Extra": 2}
MATCHES = 10
CURRIES = ("Gravy", "Dry")
# In almost everything, so sharing one of these does not make two dishes alike.
BASICS = {"Coconut", "Onion", "Garlic", "Green Chili", "Curry Powder", "Tomato"}


# A balanced dinner has at least one food from each group.
STAPLES = {"Rice", "Bread", "Wheat Flour", "Rice Flour", "Noodles", "Pasta"}
PROTEINS = {"Chicken", "Egg", "Dhal", "Soya Meat", "Chickpeas", "Green Gram", "Cheese", *FISH}
VEGETABLES = {"Beans", "Brinjal", "Cabbage", "Carrot", "Leeks", "Okra", "Pumpkin"}


STOP_WORDS = {
    "a", "an", "and", "for", "family", "of", "plan", "meal", "meals", "dinner",
    "days", "day", "with", "dinners", "s", "under", "rupees", "week", "we", "us", "our", "i", "need", "want", "food", "no", "not", "without", "budget", "lkr", "rs", "people", "please", "make", "me",
}


def _recipe_score(recipe: Recipe, words: set[str]) -> float:
    text = f"{recipe.name} {recipe.description}".lower()
    return sum(3 if word in recipe.name.lower() else 1 for word in words if word in text)


def _slots(state: Dict[str, Any]) -> list[tuple[int, str]]:
    """Every (day, meal) to fill: the whole plan, or only the days being changed."""
    days = state.get("replace_days") or range(1, state.get("days", 1) + 1)
    return [(day, meal) for day in days for meal in state.get("meal_types", ["Dinner"])]


def _blocked_foods(state: Dict[str, Any]) -> set[str]:
    return with_all_fish({*state.get("avoid_foods", []), *state.get("avoid_once", [])})


def _foods(recipe: Recipe) -> set[str]:
    return {item.product.name for item in recipe.items}


def _cost(recipe: Recipe, prices: dict[str, float]) -> float:
    """Cost for one person."""
    return sum(prices.get(item.product.name, 0) * item.quantity for item in recipe.items) / recipe.serving_count


def _money_per_dinner(state: Dict[str, Any]) -> float:
    """What one person's dinner may cost."""
    dinners = state.get("days", 1) * len(state.get("meal_types", ["Dinner"]))
    return state.get("budget", 0) / state.get("family_size", 4) / dinners


def _find_recipes(recipes: list[Recipe], state: Dict[str, Any], prices: dict[str, float]) -> list[Recipe]:
    """The R in RAG: drop refused foods, then best match first."""
    blocked = _blocked_foods(state)
    words = set(re.findall(r"[a-z]+", state.get("user_request", "").lower())) - STOP_WORDS

    # A curry is always served with rice, so refusing rice refuses every curry too.
    allowed = [
        recipe for recipe in recipes
        if not blocked & (_foods(recipe) | (set() if recipe.meal_type == "Dinner" else {"Rice"}))
    ]
    if state.get("critique"):
        return sorted(allowed, key=lambda recipe: _cost(recipe, prices))

    # A random pick that fits the money, so a family does not get the same dinners every time.
    random.shuffle(allowed)
    dinners = sorted(_cost(recipe, prices) for recipe in allowed if recipe.meal_type == "Dinner")
    # With plenty of money, the plain cheap dinners go to the back.
    nice = dinners[len(dinners) // 2] if dinners and _plate_size(state, allowed, prices)[2] else 0
    allowed.sort(key=lambda recipe: (
        _cost(recipe, prices) > _money_per_dinner(state),
        recipe.meal_type == "Dinner" and _cost(recipe, prices) < nice,
    ))
    if not words:
        return allowed

    # What the family asked for goes in front of the random pick.
    matches = None
    if allowed and IS_POSTGRES:
        try:
            matches = closest_recipes(state["user_request"], allowed, MATCHES)
        except Exception as error:  # no AI: match words instead
            print(f"[recipes] vector search failed: {error!r}")
    if matches is None:
        scores = {recipe.id: _recipe_score(recipe, words) for recipe in allowed}
        matches = sorted((recipe for recipe in allowed if scores[recipe.id]), key=lambda recipe: -scores[recipe.id])[:MATCHES]
    return matches + [recipe for recipe in allowed if recipe not in matches]


def _plate_size(state: Dict[str, Any], menu: list[Recipe], prices: dict[str, float]) -> tuple[int, int, bool]:
    """What the money allows with rice: (protein dishes, curries, papadam)."""
    if state.get("critique") or state.get("make_cheaper"):
        return 0, 2, False

    def usual(*kinds):
        costs = sorted(_cost(recipe, prices) for recipe in menu if recipe.meal_type in kinds)
        return costs[len(costs) // 2] if costs else 0

    money = _money_per_dinner(state)
    basic = RICE_KG_PER_PERSON * prices.get("Rice", 0) + 2 * usual(*CURRIES) + usual("Protein")
    if money < basic:
        return 0, 2, False
    if money < basic + usual(*CURRIES) + usual("Extra"):
        return 1, 2, False
    return 1, 3, True


def _alike(recipe: Recipe, dishes: list[Recipe]) -> bool:
    """Okra curry next to tempered okra is one vegetable twice."""
    return any((_foods(recipe) & _foods(dish)) - BASICS for dish in dishes)


def _plate(chosen: list[Recipe], menu: list[Recipe], curries: int = 2) -> list[Recipe]:
    """Rice needs a gravy and a dry curry. Keep what was chosen, and add what is missing from the menu."""
    plate = [recipe for recipe in chosen if recipe.meal_type == "Protein"][:1]
    for recipe in chosen:
        same_kind = [dish for dish in plate if dish.meal_type == recipe.meal_type]
        if recipe.meal_type in CURRIES and len(same_kind) < 2 and not _alike(recipe, plate):
            plate.append(recipe)
    for kind in (*CURRIES, "Dry"):
        have = [dish.meal_type for dish in plate if dish.meal_type in CURRIES]
        if kind not in have or len(have) < curries:
            plate += [recipe for recipe in menu if recipe.meal_type == kind and not _alike(recipe, plate)][:1]
    kinds = {dish.meal_type for dish in plate}
    return plate + [recipe for recipe in chosen if recipe.meal_type == "Extra"] if kinds.issuperset(CURRIES) else []


def _serve(names: list[str], menu: list[Recipe]) -> list[Recipe]:
    """Turn chosen names into one dinner that follows the family's rules, or nothing."""
    by_name = {recipe.name.casefold(): recipe for recipe in menu}
    chosen = [by_name[name] for name in dict.fromkeys(name.casefold() for name in names) if name in by_name]
    complete = [recipe for recipe in chosen if recipe.meal_type == "Dinner"]
    if complete:
        return complete[:1]
    return _plate(chosen, menu) if any(recipe.meal_type != "Extra" for recipe in chosen) else []


def _dinner(dishes: list[Recipe], taken: set[str], state: Dict[str, Any]) -> dict[str, Any] | None:
    """Write out one dinner with the amounts from the recipe book, or None if the family would not want it."""
    people = state.get("family_size", 4)
    amounts: dict[str, float] = {}
    for recipe in dishes:
        for item in recipe.items:
            amounts[item.product.name] = amounts.get(item.product.name, 0) + item.quantity * people / recipe.serving_count
    main = dishes[0]
    if main.meal_type in CURRIES and not state.get("replace_days"):
        # Without a protein any of the curries can give the dinner its name.
        main = next((recipe for recipe in dishes if f"Rice and {recipe.name}" not in taken), main)
    if main.meal_type == "Dinner":
        name, description = main.name, main.description
    else:
        amounts["Rice"] = amounts.get("Rice", 0) + RICE_KG_PER_PERSON * people
        name = f"Rice and {main.name}"
        description = "With " + ", ".join(recipe.name for recipe in dishes if recipe is not main)
    wanted = set(state.get("want_foods", []))
    if name in taken or (wanted and not wanted & amounts.keys()):
        return None
    return {
        "recipe_id": None,
        "recipe": name,
        "description": description,
        "cooking_time_minutes": max(recipe.cooking_time_minutes for recipe in dishes),
        "dishes": [{"name": recipe.name, "kind": recipe.meal_type} for recipe in dishes],
        "ingredients": [{"product_name": food, "quantity": round(amount, 3)} for food, amount in amounts.items()],
    }


def _has_rice(meal: dict[str, Any]) -> bool:
    return any(item["product_name"] == "Rice" for item in meal["ingredients"])


def _backup_dinners(state: Dict[str, Any], menu: list[Recipe], prices: dict[str, float]) -> list[list[Recipe]]:
    """Dinners put together by rules, for when Gemini is down or chose something that is not allowed."""
    kinds = {kind: [recipe for recipe in menu if recipe.meal_type == kind] for kind in CHOICES}
    proteins, curries, papadam = _plate_size(state, menu, prices)
    extras = [recipe for recipe in kinds["Extra"] if papadam and recipe.name == "Papadam"]
    plates = []
    for turn, main in enumerate(kinds["Protein"] if proteins and kinds["Protein"] else kinds["Gravy"] + kinds["Dry"]):
        # Start from a different curry each time, so the sides change from day to day.
        sides = [recipe for kind in CURRIES for recipe in kinds[kind][turn % max(1, len(kinds[kind])):] + kinds[kind]]
        plates.append(_plate([main, *extras], sides, curries))

    def cost(dishes):
        rice = 0 if dishes[0].meal_type == "Dinner" else RICE_KG_PER_PERSON * prices.get("Rice", 0)
        return rice + sum(_cost(recipe, prices) for recipe in dishes)

    options = [dishes for pair in zip_longest(plates, ([recipe] for recipe in kinds["Dinner"])) for dishes in pair if dishes]
    avoid = set(state.get("avoid_products", []))
    options.sort(key=lambda dishes: any(avoid & _foods(recipe) for recipe in dishes))
    asked = set(foods_in(state.get("user_request", ""), prices))
    options.sort(key=lambda dishes: not any(asked & _foods(recipe) for recipe in dishes))
    if state.get("make_cheaper"):
        limit = state["replaced_cost"] / state.get("family_size", 4)
        return sorted((dishes for dishes in options if cost(dishes) < limit), key=cost)
    if state.get("critique"):
        return sorted(options, key=cost)
    return sorted(options, key=lambda dishes: cost(dishes) > _money_per_dinner(state))


def _cheapest_balanced(menu: list[Recipe], prices: dict[str, float]) -> list[list[Recipe]]:
    """Every dinner with a staple, a protein and a vegetable, cheapest first."""
    def of(kind):
        return [recipe for recipe in menu if recipe.meal_type == kind]

    options = [[recipe] for recipe in of("Dinner")]
    pairs = [[gravy, dry] for gravy in of("Gravy") for dry in of("Dry") if not _alike(gravy, [dry])]
    options += pairs + [[protein, *pair] for protein in of("Protein") for pair in pairs]

    def balanced(dishes):
        foods = set().union(*map(_foods, dishes)) | (set() if dishes[0].meal_type == "Dinner" else {"Rice"})
        return foods & STAPLES and foods & PROTEINS and foods & VEGETABLES

    return sorted(filter(balanced, options), key=lambda dishes: sum(_cost(recipe, prices) for recipe in dishes))


def _replaced_names(state: Dict[str, Any]) -> set[str]:
    return {meal["recipe"] for meal in state.get("current_meals", []) if meal["day"] in state["replace_days"]}


def _fill(picks: list[list[Recipe]], state: Dict[str, Any], backups: list[list[Recipe]]) -> tuple[list[dict[str, Any]], int]:
    """Make every dinner from the picks, and use a backup for each one that breaks a rule. Returns (dinners, picks used)."""
    slots = _slots(state)
    replacing = state.get("replace_days") or []
    kept = [meal for meal in state.get("current_meals", []) if meal["day"] not in replacing]
    taken = {meal["recipe"] for meal in kept} | (_replaced_names(state) if replacing else set())
    # Nobody wants rice every day, so at most every other dinner has it.
    rice_left = (len(slots) + len(kept) + 1) // 2 - sum(map(_has_rice, kept))
    dinners, used = [], 0

    def add(dishes, strict=True):
        nonlocal rice_left
        meal = _dinner(dishes, taken if strict else set(), state) if dishes else None
        if not meal or (strict and _has_rice(meal) and rice_left < 1):
            return False
        rice_left -= _has_rice(meal)
        taken.add(meal["recipe"])
        dinners.append(meal)
        return True

    for dishes in picks[:len(slots)]:
        used += add(dishes)
    for dishes in backups:
        if len(dinners) < len(slots):
            add(dishes)
    # Too few choices left, as after refusing many foods: rice more often or a repeat is better than no plan.
    if not replacing:
        for dishes in backups * len(slots):
            if len(dinners) < len(slots):
                add(dishes, strict=False)
    elif len(dinners) < len(slots):
        for dishes in backups:
            if len(dinners) < len(slots) and (meal := _dinner(dishes, taken, state)):
                taken.add(meal["recipe"])
                dinners.append(meal)
    if len(dinners) < len(slots):
        return [], 0
    if not replacing:
        rice, other = [meal for meal in dinners if _has_rice(meal)], [meal for meal in dinners if not _has_rice(meal)]
        first, second = (rice, other) if len(rice) >= len(other) else (other, rice)
        dinners = [meal for pair in zip_longest(first, second) for meal in pair if meal]
    return [{"day": day, "meal": kind, **meal} for (day, kind), meal in zip(slots, dinners)], used


def plan_meals(state: Dict[str, Any]) -> Dict[str, Any]:
    started = time.perf_counter()
    db = state["db"]
    recipes = db.query(Recipe).options(selectinload(Recipe.items).joinedload(RecipeItem.product)).all()
    if not recipes:
        summary = "The SQL recipe or product catalog is empty."
        return {
            "error": summary,
            "trace": [{"agent": "Meal Planner", "status": "failed", "summary": summary, "duration_ms": 0, "ai_used": False}],
        }

    prices = cheapest_prices(db)
    # A dish is only offered when shops sell everything in it.
    found = _find_recipes([recipe for recipe in recipes if _foods(recipe) <= prices.keys()], state, prices)
    people = state.get("family_size", 4)

    def choices(kind):
        return [
            {"name": recipe.name, "description": recipe.description, "cost_lkr": round(_cost(recipe, prices) * people)}
            for recipe in [recipe for recipe in found if recipe.meal_type == kind][:CHOICES[kind]]
        ]

    proteins, curries, papadam = _plate_size(state, found, prices)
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
        "money_per_dinner_lkr": round(_money_per_dinner(state) * people),
        "with_rice_serve": f"{proteins} protein dish, {curries} curries" + (" and papadam" if papadam else ""),
        "rice_cost_lkr": round(RICE_KG_PER_PERSON * prices.get("Rice", 0) * people),
        "complete_dinners": choices("Dinner"),
        "protein_dishes": choices("Protein"),
        "gravy_curries": choices("Gravy"),
        "dry_curries": choices("Dry"),
        "extras": choices("Extra"),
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
        "You are the Meal Planner Agent for a Sri Lankan household. Choose the dishes for exactly the requested number of "
        "meal slots, one for every requested meal type on every day. Each slot is one of two things. "
        "(1) A complete dinner: dishes holds ONE name from complete_dinners. "
        "(2) Rice and curry: dishes holds names from protein_dishes, gravy_curries, dry_curries and extras, as many as with_rice_serve says, "
        "with the protein first. Rice is added for you. "
        "Families do not like rice every day, so use rice and curry for at most every other slot; fried rice and kiribath "
        "also count as rice. With rice, choose curries that go together: always at least one gravy and one dry, never the same "
        "vegetable twice, never two in white coconut milk, and never two proteins. No two slots may have the same complete dinner or the same protein. "
        "Copy names EXACTLY. The cost_lkr of a dish is for the whole family: keep the total of all slots within budget_lkr, "
        "and when there is plenty of money choose nicer dinners such as pasta or chicken. Follow user_request and "
        "dietary_preferences."
    )
    if critique:
        system_instruction += (
            " This is a REVISION. The previous plan was over budget. You MUST follow critic_instruction "
            "and materially reduce cost: avoid or cut back the products listed in avoid_or_reduce_products "
            "and choose dishes with a lower cost_lkr. Keep the same number of meal slots."
        )
    if replacing:
        system_instruction += (
            " The family is changing a saved plan. Create ONLY the replacement dinners, following user_request. "
            "They must be different dishes from dinners_already_planned and dinners_to_replace. If must_use_one_of "
            "is not empty, each one must use a product from it. If replacement_must_cost_less_than_lkr is set, "
            "keep the total cost_lkr of each replacement, with rice, clearly below that amount."
        )
    backups = _backup_dinners(state, found, prices)
    least, _ = ([], 0) if replacing else _fill([], state, _cheapest_balanced(found, prices))
    least_cost = sum(prices[item["product_name"]] * item["quantity"] for meal in least for item in meal["ingredients"])
    impossible = bool(least) and least_cost > state.get("budget", 0) + CLOSE_ENOUGH
    # The last try also uses it, because two tries by Gemini did not fit the money.
    use_least = impossible or (bool(least) and state.get("attempts", 0) >= MAX_ATTEMPTS - 1)
    candidate_models = [] if use_least else list(dict.fromkeys([planning_model(), fast_model()]))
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
            meal_plan, used = _fill([_serve(meal.dishes, found) for meal in result.meal_plan], state, backups)
            if not used:
                raise ValueError("Gemini chose no dinner that follows the rules")
            fixed = expected_slots - used
            reasoning = result.reasoning
            ai_used = True
            used_model = candidate_model
            break
        except Exception as error:
            ai_errors.append(f"{candidate_model}: {error}")

    if use_least:
        meal_plan = least
    elif not ai_used:
        meal_plan, _ = _fill([], state, backups)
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
        for recipe in found[:10]
    ]
    duration = int((time.perf_counter() - started) * 1000)
    summary = (
        f"{'Gemini generated' if ai_used else 'SQL fallback generated'} {changed} varied meal slot(s) "
        f"for {state.get('days', 1)} day(s)."
    )
    if use_least:
        summary = f"The budget is too small for a normal plan, so the rules made the cheapest balanced one for {state.get('days', 1)} day(s)."
    if ai_used and fixed:
        summary += f" The rules replaced {fixed} that did not fit."
    if ai_errors and not ai_used:
        summary += f" Fallback reason: {ai_errors[-1][:180]}"
    elif ai_errors and ai_used:
        summary += f" Retried successfully with {used_model}."
    return {
        # Planning again cannot help when even the cheapest plan costs too much.
        **({"max_attempts": 1} if impossible else {}),
        "meal_plan": meal_plan,
        "retrieved_recipes": retrieved,
        "meal_plan_reasoning": reasoning,
        "ai_used": ai_used or state.get("ai_used", False),
        "ai_model": used_model if ai_used else state.get("ai_model"),
        "planner_ai_used": ai_used,
        "planner_model": used_model,
        "trace": [{"agent": "Meal Planner", "status": "completed", "summary": summary, "duration_ms": duration, "ai_used": ai_used}],
    }
