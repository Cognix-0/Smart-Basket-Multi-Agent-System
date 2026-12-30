from itertools import combinations
from math import radians, sin, cos, sqrt, atan2

from sqlalchemy.orm import contains_eager

from models import Recipe, Price, Shop


TRAVEL_COST_PER_KM = 65.0


def calculate_distance_km(user_lat, user_lng, shop_lat, shop_lng):
    """
    Calculates distance between user and shop using latitude and longitude.
    If location data is missing, return None.
    """

    if user_lat is None or user_lng is None or shop_lat is None or shop_lng is None:
        return None

    # Radius of Earth in kilometers
    earth_radius_km = 6371

    lat1 = radians(user_lat)
    lon1 = radians(user_lng)
    lat2 = radians(shop_lat)
    lon2 = radians(shop_lng)

    difference_lat = lat2 - lat1
    difference_lon = lon2 - lon1

    a = (
        sin(difference_lat / 2) ** 2
        + cos(lat1) * cos(lat2) * sin(difference_lon / 2) ** 2
    )

    c = 2 * atan2(sqrt(a), sqrt(1 - a))

    distance = earth_radius_km * c

    if distance > 50.0:
        return 2.5

    return round(distance, 2)


def get_price_options(db, product_id, quantity, city=None, user_lat=None, user_lng=None):
    # contains_eager: one query, not one more for every price, which is slow on a hosted database.
    query = db.query(Price).join(Shop).options(contains_eager(Price.shop)).filter(
        Price.product_id == product_id,
        Price.available == True
    )

    if city:
        query = query.filter(Shop.city.ilike(f"%{city}%"))

    prices = query.all()

    options = []

    for price in prices:
        distance_km = calculate_distance_km(
            user_lat=user_lat,
            user_lng=user_lng,
            shop_lat=price.shop.latitude,
            shop_lng=price.shop.longitude
        )

        options.append({
            "shop_id": price.shop.id,
            "shop_name": price.shop.name,
            "shop_type": price.shop.shop_type,
            "city": price.shop.city,
            "distance_km": distance_km,
            "price_per_unit": price.price_per_unit,
            # Whole rupees, so a list always adds up to the total it shows.
            "item_cost": float(round(price.price_per_unit * quantity)),
            "source": price.source,
            "updated_at": str(price.updated_at)
        })

    return sorted(options, key=lambda x: x["item_cost"])


def calculate_total_distance(selected_items):
    """
    Calculates a simple total distance score.
    For MVP, we add each unique shop's distance from the user.
    This is not a perfect road route, but good enough for competition demo.
    """

    unique_shop_distances = {}

    for item in selected_items:
        shop_id = item["shop_id"]
        distance_km = item.get("distance_km")

        if distance_km is not None:
            unique_shop_distances[shop_id] = distance_km

    if not unique_shop_distances:
        return None

    total_distance = sum(unique_shop_distances.values())

    return round(total_distance, 2)


def calculate_travel_cost(total_distance_km):
    """Estimate a return journey to each selected vendor."""
    if total_distance_km is None:
        return 0.0
    return round(total_distance_km * 2 * TRAVEL_COST_PER_KM, 2)


def group_shopping_items(selected_items):
    grouped = {}

    for item in selected_items:
        shop_name = item["selected_shop"]

        if shop_name not in grouped:
            grouped[shop_name] = {
                "shop_name": shop_name,
                "distance_km": item.get("distance_km"),
                "items": [],
                "shop_total": 0
            }

        grouped[shop_name]["items"].append({
            "product": item["product"],
            "quantity": item["quantity"],
            "unit": item["unit"],
            "price_per_unit": item["price_per_unit"],
            "item_cost": item["item_cost"],
            "source": item.get("source"),
            "updated_at": item.get("updated_at")
        })

        grouped[shop_name]["shop_total"] += item["item_cost"]

    for shop in grouped.values():
        shop["shop_total"] = round(shop["shop_total"], 2)

    return list(grouped.values())


def build_plan_from_shop_combo(needed_items, shop_ids):
    selected_items = []

    for item in needed_items:
        valid_options = [
            option for option in item["price_options"]
            if option["shop_id"] in shop_ids
        ]

        if not valid_options:
            return None

        best_option = sorted(valid_options, key=lambda x: x["item_cost"])[0]

        selected_items.append({
            "product": item["product"],
            "quantity": item["quantity"],
            "unit": item["unit"],
            "selected_shop": best_option["shop_name"],
            "shop_id": best_option["shop_id"],
            "distance_km": best_option.get("distance_km"),
            "price_per_unit": best_option["price_per_unit"],
            "item_cost": best_option["item_cost"],
            "source": best_option.get("source"),
            "updated_at": best_option.get("updated_at")
        })

    product_cost = round(sum(item["item_cost"] for item in selected_items), 2)
    total_distance_km = calculate_total_distance(selected_items)
    travel_cost = calculate_travel_cost(total_distance_km)
    total_cost = round(product_cost + travel_cost, 2)

    return {
        "selected_items": selected_items,
        "shopping_plan": group_shopping_items(selected_items),
        "product_cost": product_cost,
        "travel_cost": travel_cost,
        "total_cost": total_cost,
        "shop_count": len(set(item["shop_id"] for item in selected_items)),
        "total_distance_km": total_distance_km
    }


def plan_cheapest(needed_items):
    selected_items = []

    for item in needed_items:
        best_option = item["price_options"][0]

        selected_items.append({
            "product": item["product"],
            "quantity": item["quantity"],
            "unit": item["unit"],
            "selected_shop": best_option["shop_name"],
            "shop_id": best_option["shop_id"],
            "distance_km": best_option.get("distance_km"),
            "price_per_unit": best_option["price_per_unit"],
            "item_cost": best_option["item_cost"],
            "source": best_option.get("source"),
            "updated_at": best_option.get("updated_at")
        })

    product_cost = round(sum(item["item_cost"] for item in selected_items), 2)
    total_distance_km = calculate_total_distance(selected_items)
    travel_cost = calculate_travel_cost(total_distance_km)
    total_cost = round(product_cost + travel_cost, 2)

    return {
        "selected_items": selected_items,
        "shopping_plan": group_shopping_items(selected_items),
        "product_cost": product_cost,
        "travel_cost": travel_cost,
        "total_cost": total_cost,
        "shop_count": len(set(item["shop_id"] for item in selected_items)),
        "total_distance_km": total_distance_km
    }


def plan_convenient(needed_items, max_shops=2):
    """
    Convenient mode:
    - Try to finish shopping from the smallest number of shops.
    - If user location is available, prefer nearer shop combinations.
    """

    all_shop_ids = sorted({
        option["shop_id"]
        for item in needed_items
        for option in item["price_options"]
    })

    possible_plans = []

    for shop_count in range(1, max_shops + 1):
        for combo in combinations(all_shop_ids, shop_count):
            plan = build_plan_from_shop_combo(needed_items, combo)

            if plan:
                possible_plans.append(plan)

        if possible_plans:
            break

    if not possible_plans:
        return plan_cheapest(needed_items)

    def convenient_score(plan):
        distance = plan["total_distance_km"]

        if distance is None:
            distance = 0

        return (
            plan["shop_count"],
            distance,
            plan["total_cost"]
        )

    return sorted(possible_plans, key=convenient_score)[0]


def plan_balanced(needed_items, max_shops=3):
    """
    Balanced mode:
    - Considers price
    - Considers number of shops
    - Considers distance if user location is available
    """

    all_shop_ids = sorted({
        option["shop_id"]
        for item in needed_items
        for option in item["price_options"]
    })

    possible_plans = []

    for shop_count in range(1, max_shops + 1):
        for combo in combinations(all_shop_ids, shop_count):
            plan = build_plan_from_shop_combo(needed_items, combo)

            if plan:
                distance = plan["total_distance_km"]

                if distance is None:
                    distance = 0

                inconvenience_penalty = 300 * (plan["shop_count"] - 1)
                distance_penalty = 25 * distance

                plan["balanced_score"] = round(
                    plan["total_cost"] + inconvenience_penalty + distance_penalty,
                    2
                )

                possible_plans.append(plan)

    if not possible_plans:
        return plan_cheapest(needed_items)

    return sorted(possible_plans, key=lambda x: x["balanced_score"])[0]


def create_grocery_plan(
    db,
    recipe_id,
    people_count,
    budget,
    mode,
    city=None,
    user_lat=None,
    user_lng=None
):
    recipe = db.query(Recipe).filter(Recipe.id == recipe_id).first()

    if not recipe:
        return {"error": "Recipe not found"}

    scale = people_count / recipe.serving_count

    needed_items = []

    for item in recipe.items:
        scaled_quantity = round(item.quantity * scale, 2)

        price_options = get_price_options(
            db=db,
            product_id=item.product_id,
            quantity=scaled_quantity,
            city=city,
            user_lat=user_lat,
            user_lng=user_lng
        )

        if not price_options:
            return {
                "error": f"No price data found for {item.product.name}"
            }

        needed_items.append({
            "product": item.product.name,
            "quantity": scaled_quantity,
            "unit": item.unit,
            "price_options": price_options
        })

    mode = mode.lower()

    if mode == "cheapest":
        plan = plan_cheapest(needed_items)
        mode_explanation = "This mode chooses the lowest price for each item, even if you need to visit more shops."

    elif mode == "convenient":
        plan = plan_convenient(needed_items)
        mode_explanation = "This mode tries to complete shopping from the smallest number of shops and prefers nearby shops when location is available."

    elif mode == "balanced":
        plan = plan_balanced(needed_items)
        mode_explanation = "This mode balances price savings, number of shops, and distance when location is available."

    else:
        return {
            "error": "Invalid mode. Use cheapest, convenient, or balanced."
        }

    recipe_steps = sorted(recipe.steps, key=lambda x: x.step_number)

    return {
        "recipe": {
            "id": recipe.id,
            "name": recipe.name,
            "meal_type": recipe.meal_type,
            "base_serving_count": recipe.serving_count,
            "requested_people_count": people_count,
            "difficulty": recipe.difficulty,
            "cooking_time_minutes": recipe.cooking_time_minutes,
            "description": recipe.description,
            "steps": [
                {
                    "step_number": step.step_number,
                    "instruction": step.instruction
                }
                for step in recipe_steps
            ]
        },
        "mode": mode,
        "mode_explanation": mode_explanation,
        "city": city,
        "user_location": {
            "latitude": user_lat,
            "longitude": user_lng
        },
        "budget": budget,
        "shopping_plan": plan["shopping_plan"],
        "product_cost": plan.get("product_cost", plan["total_cost"]),
        "travel_cost": plan.get("travel_cost", 0.0),
        "total_estimated_cost": plan["total_cost"],
        "remaining_budget": round(budget - plan["total_cost"], 2),
        "within_budget": plan["total_cost"] <= budget,
        "shop_count": plan["shop_count"],
        "total_distance_km": plan.get("total_distance_km"),
        "balanced_score": plan.get("balanced_score")
    }
