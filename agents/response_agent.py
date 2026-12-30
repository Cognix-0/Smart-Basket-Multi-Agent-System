import time
from typing import Any, Dict

from agents.critic_agent import CLOSE_ENOUGH


def _app_response(state: Dict[str, Any]) -> Dict[str, Any]:
    """Short, everyday words for the plan screen."""
    plan = state.get("shopping_result")
    before = state.get("current_plan")
    if state.get("error") and not (before and state.get("make_cheaper")):
        return {"assistant_response": state["error"]}
    if not before:
        if -plan["remaining_budget"] <= CLOSE_ENOUGH:
            return {"assistant_response": "Here is your dinner plan. I can only plan dinners for now. Want to change anything?"}
        return {"assistant_response": (
            f"Rs. {state['budget']:,.0f} is not enough to feed {state['family_size']} "
            f"{'person' if state['family_size'] == 1 else 'people'} for {state['days']} {'day' if state['days'] == 1 else 'days'}. "
            f"The least you need for balanced dinners is about Rs. {plan['total_estimated_cost']:,.0f}, so I planned that for you."
        )}

    # When no cheaper dinner was found, plan is still the old one, so this is 0.
    saved = before["total_estimated_cost"] - plan["total_estimated_cost"]
    if state.get("make_cheaper") and saved <= 0:
        message = "I could not find a cheaper dinner."
        if before["remaining_budget"] < 0:
            message += f" Your plan is still Rs. {-before['remaining_budget']:,.0f} over your budget. Try fewer days or more money."
        # Asked for cheaper, so never swap in something that costs the same or more.
        return {"assistant_response": message, "shopping_result": before}

    day_names = {meal["day"]: meal["day_name"] for meal in state["current_meals"]}
    changes = [
        f"{day_names[meal['day']]} is now {meal['recipe']}."
        for meal in plan["meal_plan"] if meal["day"] in state["replace_days"]
    ]
    cost = "The cost stays the same." if not saved else (
        f"You save Rs. {saved:,.0f}." if saved > 0 else f"It costs Rs. {-saved:,.0f} more."
    )
    return {"assistant_response": " ".join([*changes, cost])}


def compose_response(state: Dict[str, Any]) -> Dict[str, Any]:
    started = time.perf_counter()
    if state.get("app"):
        return {
            **_app_response(state),
            "trace": [{"agent": "Response Composer", "status": "completed", "summary": "Wrote a short reply.", "duration_ms": 0}],
        }
    if state.get("error"):
        message = f"I could not complete this plan: {state['error']}"
    else:
        # The Critic keeps the cheapest basket it saw; prefer it so a final
        # revision can never hand back something worse than an earlier pass.
        best = state.get("best_result")
        result = state["shopping_result"]
        if best and (best.get("total_estimated_cost") or float("inf")) < (result.get("total_estimated_cost") or float("inf")):
            result = best
        meal_names = ", ".join(dict.fromkeys(meal["recipe"] for meal in result["meal_plan"]))
        over = -result["remaining_budget"]
        # The Critic accepts a basket within a small tolerance of the budget, so
        # a few rupees over should not be reported as a budget failure.
        near = max(1.0, (result.get("budget") or 0.0) * 0.02)
        if result["within_budget"]:
            budget_line = f"You stay Rs. {result['remaining_budget']:,.2f} under budget."
        elif over <= near:
            budget_line = f"That lands on budget, just Rs. {over:,.2f} over."
        else:
            budget_line = f"This is Rs. {over:,.2f} over budget; try Budget mode or fewer meals."
        attempts = state.get("attempts", 0)
        revision_line = (
            f" I revised the plan {attempts} time(s) to fit your budget."
            if attempts else ""
        )
        message = (
            f"I planned {len(result['meal_plan'])} meal(s): {meal_names}. "
            f"The {result['mode'].title()} workflow splits {len(result['ingredients'])} ingredients across "
            f"{result['shop_count']} vendor(s) for an estimated Rs. {result['total_estimated_cost']:,.2f}, "
            f"including Rs. {result['travel_cost']:,.2f} in travel. {budget_line}{revision_line}"
        )
    duration = int((time.perf_counter() - started) * 1000)
    return {
        "assistant_response": message,
        "trace": [{"agent": "Response Composer", "status": "completed", "summary": "Built the unified chatbot response.", "duration_ms": duration}],
    }
