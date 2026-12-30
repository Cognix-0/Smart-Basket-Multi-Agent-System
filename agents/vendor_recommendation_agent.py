import time
from typing import Any, Dict


def recommend_vendors(state: Dict[str, Any]) -> Dict[str, Any]:
    started = time.perf_counter()
    result = state.get("shopping_result", {})
    recommendations = []
    for rank, shop in enumerate(sorted(result.get("shopping_plan", []), key=lambda value: value["shop_total"]), start=1):
        recommendations.append({
            "rank": rank,
            "shop_name": shop["shop_name"],
            "basket_subtotal": shop["shop_total"],
            "distance_km": shop.get("distance_km"),
            "item_count": len(shop.get("items", [])),
            "reason": "Selected by the optimizer for basket coverage, price, and travel impact.",
        })
    result["vendor_recommendations"] = recommendations
    duration = int((time.perf_counter() - started) * 1000)
    summary = f"Ranked {len(recommendations)} selected vendor(s) and prepared the split shopping route."
    return {
        "shopping_result": result,
        "vendor_recommendations": recommendations,
        "trace": [{"agent": "Vendor Recommender", "status": "completed", "summary": summary, "duration_ms": duration}],
    }
