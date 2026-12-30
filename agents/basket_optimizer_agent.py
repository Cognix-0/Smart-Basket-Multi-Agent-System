import time
from typing import Any, Dict

from planner import get_price_options, plan_balanced, plan_cheapest, plan_convenient


def optimize_basket(state: Dict[str, Any]) -> Dict[str, Any]:
    started = time.perf_counter()
    db = state["db"]
    needed_items = []
    unavailable = []

    for ingredient in state.get("ingredients", []):
        options = get_price_options(
            db=db,
            product_id=ingredient["product_id"],
            quantity=ingredient["quantity"],
            city=state.get("city"),
            user_lat=state.get("user_lat"),
            user_lng=state.get("user_lng"),
        )
        if not options:
            unavailable.append(ingredient["name"])
            continue
        needed_items.append({
            "product": ingredient["name"],
            "quantity": ingredient["quantity"],
            "unit": ingredient["unit"],
            "price_options": options,
        })

    if not needed_items:
        summary = "No ingredient could be matched to an available vendor price."
        return {
            "error": summary,
            "trace": [{"agent": "Basket Optimizer", "status": "failed", "summary": summary, "duration_ms": 0}],
        }

    mode = state.get("shopping_mode", "balanced")
    if mode == "cheapest":
        plan = plan_cheapest(needed_items)
        explanation = "Lowest shelf prices are prioritized, with extra vendors allowed when savings justify the trip."
    elif mode == "convenient":
        plan = plan_convenient(needed_items, max_shops=2)
        explanation = "The basket is limited to one or two nearby vendors to reduce shopping effort."
    else:
        plan = plan_balanced(needed_items, max_shops=3)
        explanation = "Shelf price, return travel cost, distance, and a two-to-three vendor target are balanced."

    budget = state.get("budget", 5000.0)
    result = {
        "mode": mode,
        "mode_explanation": explanation,
        "city": state.get("city"),
        "budget": budget,
        "meal_plan": state.get("meal_plan", []),
        "ingredients": state.get("ingredients", []),
        "shopping_plan": plan["shopping_plan"],
        "product_cost": plan.get("product_cost", plan["total_cost"]),
        "travel_cost": plan.get("travel_cost", 0.0),
        "total_estimated_cost": plan["total_cost"],
        "remaining_budget": round(budget - plan["total_cost"], 2),
        "within_budget": plan["total_cost"] <= budget,
        "shop_count": plan["shop_count"],
        "total_distance_km": plan.get("total_distance_km"),
        "unavailable_items": unavailable,
    }
    duration = int((time.perf_counter() - started) * 1000)
    summary = f"Optimized {len(needed_items)} items across {plan['shop_count']} vendor(s) for Rs. {plan['total_cost']:,.2f}."
    return {
        "shopping_result": result,
        "total_cost": plan["total_cost"],
        "trace": [{"agent": "Basket Optimizer", "status": "completed", "summary": summary, "duration_ms": duration}],
    }
