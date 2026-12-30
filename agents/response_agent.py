import time
from typing import Any, Dict


def compose_response(state: Dict[str, Any]) -> Dict[str, Any]:
    started = time.perf_counter()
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
