import math
import time
from collections import defaultdict
from typing import Any, Dict

from models import Product, Recipe


def parse_ingredients(state: Dict[str, Any]) -> Dict[str, Any]:
    started = time.perf_counter()
    db = state["db"]
    family_size = state.get("family_size", 4)
    products = db.query(Product).all()
    products_by_name = {product.name.casefold(): product for product in products}
    aggregated: dict[int, Dict[str, Any]] = defaultdict(dict)
    unmatched = []

    for meal in state.get("meal_plan", []):
        ai_ingredients = meal.get("ingredients", [])
        if ai_ingredients:
            for ingredient in ai_ingredients:
                product = products_by_name.get(ingredient["product_name"].casefold())
                if not product:
                    unmatched.append(ingredient["product_name"])
                    continue
                current = aggregated.get(product.id)
                if current:
                    current["quantity"] += ingredient["quantity"]
                    current["recipe_uses"] += 1
                else:
                    aggregated[product.id] = {
                        "product_id": product.id,
                        "name": product.name,
                        "quantity": ingredient["quantity"],
                        "unit": product.unit,
                        "recipe_uses": 1,
                    }
            continue

        recipe_id = meal.get("recipe_id")
        recipe = db.query(Recipe).filter(Recipe.id == recipe_id).first() if recipe_id else None
        if not recipe:
            continue
        scale = family_size / max(recipe.serving_count, 1)
        for item in recipe.items:
            current = aggregated.get(item.product_id)
            quantity = item.quantity * scale
            if current:
                current["quantity"] += quantity
                current["recipe_uses"] += 1
            else:
                aggregated[item.product_id] = {
                    "product_id": item.product_id,
                    "name": item.product.name,
                    "quantity": quantity,
                    "unit": item.unit,
                    "recipe_uses": 1,
                }

    ingredients = []
    for item in aggregated.values():
        # Round up to what a shop can sell: whole eggs and packets, or steps of 50 g.
        steps = 20 if item["unit"] == "kg" else 1
        item["quantity"] = math.ceil(item["quantity"] * steps - 0.001) / steps
        ingredients.append(item)
    ingredients.sort(key=lambda item: item["name"])

    duration = int((time.perf_counter() - started) * 1000)
    summary = f"Standardized and aggregated {len(ingredients)} catalog ingredients for {family_size} people."
    if unmatched:
        summary += f" Ignored {len(unmatched)} unmatched AI ingredient name(s)."
    return {
        "ingredients": ingredients,
        "trace": [{"agent": "Ingredient Parser", "status": "completed", "summary": summary, "duration_ms": duration, "ai_used": state.get("ai_used", False)}],
    }
