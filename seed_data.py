import json
import sys
from pathlib import Path

from database import Base, engine, SessionLocal
from models import Shop, Product, Price, PriceHistory, Recipe, RecipeItem, RecipeStep
from morning_price_bot import import_price_csv


def seed_database():
    Base.metadata.create_all(bind=engine)

    db = SessionLocal()

    # Clear old data
    db.query(RecipeStep).delete()
    db.query(RecipeItem).delete()
    db.query(Recipe).delete()
    db.query(PriceHistory).delete()
    db.query(Price).delete()
    db.query(Product).delete()
    db.query(Shop).delete()
    db.commit()

    # Shops
    shops = [
        Shop(name="Keells Galle", shop_type="supermarket", city="Galle", latitude=6.0535, longitude=80.2210),
        Shop(name="Cargills Food City Galle", shop_type="supermarket", city="Galle", latitude=6.0540, longitude=80.2200),
        Shop(name="Arpico Supercentre Galle", shop_type="supermarket", city="Galle", latitude=6.0550, longitude=80.2220),
        Shop(name="Nimal Stores", shop_type="local_shop", city="Galle", latitude=6.0560, longitude=80.2230),
        Shop(name="Fresh Mart Local Shop", shop_type="local_shop", city="Galle", latitude=6.0520, longitude=80.2240),
    ]

    db.add_all(shops)
    db.commit()

    # Products
    products = [
        Product(name="Rice", category="Grain", unit="kg"),
        Product(name="Dhal", category="Grain", unit="kg"),
        Product(name="Chicken", category="Meat", unit="kg"),
        Product(name="Egg", category="Protein", unit="piece"),
        Product(name="Coconut", category="Vegetable", unit="piece"),
        Product(name="Onion", category="Vegetable", unit="kg"),
        Product(name="Tomato", category="Vegetable", unit="kg"),
        Product(name="Potato", category="Vegetable", unit="kg"),
        Product(name="Green Chili", category="Vegetable", unit="kg"),
        Product(name="Curry Powder", category="Spice", unit="packet"),
        Product(name="Carrot", category="Vegetable", unit="kg"),
        Product(name="Beans", category="Vegetable", unit="kg"),
        Product(name="Soya Meat", category="Protein", unit="packet"),
        Product(name="Noodles", category="Grain", unit="packet"),
    ]

    db.add_all(products)
    db.commit()

    product_map = {p.name: p for p in db.query(Product).all()}
    shop_map = {s.name: s for s in db.query(Shop).all()}

        # Price data: price per product unit
    # This demo data is designed so:
    # cheapest mode uses several shops,
    # convenient mode uses one supermarket,
    # balanced mode usually uses two shops.
    price_data = [
        # Rice
        ("Rice", "Keells Galle", 380),
        ("Rice", "Cargills Food City Galle", 400),
        ("Rice", "Arpico Supercentre Galle", 410),
        ("Rice", "Nimal Stores", 300),
        ("Rice", "Fresh Mart Local Shop", 340),

        # Dhal
        ("Dhal", "Keells Galle", 720),
        ("Dhal", "Cargills Food City Galle", 700),
        ("Dhal", "Arpico Supercentre Galle", 740),
        ("Dhal", "Nimal Stores", 600),
        ("Dhal", "Fresh Mart Local Shop", 680),

        # Chicken
        ("Chicken", "Keells Galle", 1650),
        ("Chicken", "Cargills Food City Galle", 1580),
        ("Chicken", "Arpico Supercentre Galle", 1700),
        ("Chicken", "Fresh Mart Local Shop", 1250),

        # Egg
        ("Egg", "Keells Galle", 70),
        ("Egg", "Cargills Food City Galle", 68),
        ("Egg", "Arpico Supercentre Galle", 72),
        ("Egg", "Nimal Stores", 64),
        ("Egg", "Fresh Mart Local Shop", 63),

        # Coconut
        ("Coconut", "Keells Galle", 160),
        ("Coconut", "Cargills Food City Galle", 155),
        ("Coconut", "Arpico Supercentre Galle", 165),
        ("Coconut", "Nimal Stores", 100),
        ("Coconut", "Fresh Mart Local Shop", 115),

        # Onion
        ("Onion", "Keells Galle", 520),
        ("Onion", "Cargills Food City Galle", 500),
        ("Onion", "Arpico Supercentre Galle", 540),
        ("Onion", "Nimal Stores", 420),
        ("Onion", "Fresh Mart Local Shop", 340),

        # Tomato
        ("Tomato", "Keells Galle", 460),
        ("Tomato", "Cargills Food City Galle", 480),
        ("Tomato", "Arpico Supercentre Galle", 470),
        ("Tomato", "Nimal Stores", 330),
        ("Tomato", "Fresh Mart Local Shop", 260),

        # Potato
        ("Potato", "Keells Galle", 430),
        ("Potato", "Cargills Food City Galle", 420),
        ("Potato", "Arpico Supercentre Galle", 440),
        ("Potato", "Nimal Stores", 360),
        ("Potato", "Fresh Mart Local Shop", 390),

        # Green Chili
        ("Green Chili", "Keells Galle", 950),
        ("Green Chili", "Cargills Food City Galle", 930),
        ("Green Chili", "Arpico Supercentre Galle", 970),
        ("Green Chili", "Nimal Stores", 620),
        ("Green Chili", "Fresh Mart Local Shop", 700),

        # Curry Powder
        ("Curry Powder", "Keells Galle", 200),
        ("Curry Powder", "Cargills Food City Galle", 240),
        ("Curry Powder", "Arpico Supercentre Galle", 250),
        ("Curry Powder", "Nimal Stores", 260),

        # Carrot
        ("Carrot", "Keells Galle", 620),
        ("Carrot", "Cargills Food City Galle", 600),
        ("Carrot", "Arpico Supercentre Galle", 640),
        ("Carrot", "Nimal Stores", 470),
        ("Carrot", "Fresh Mart Local Shop", 450),

        # Beans
        ("Beans", "Keells Galle", 650),
        ("Beans", "Cargills Food City Galle", 620),
        ("Beans", "Arpico Supercentre Galle", 670),
        ("Beans", "Nimal Stores", 490),
        ("Beans", "Fresh Mart Local Shop", 460),

        # Soya Meat
        ("Soya Meat", "Keells Galle", 280),
        ("Soya Meat", "Cargills Food City Galle", 270),
        ("Soya Meat", "Arpico Supercentre Galle", 290),
        ("Soya Meat", "Nimal Stores", 230),
        ("Soya Meat", "Fresh Mart Local Shop", 240),

        # Noodles
        ("Noodles", "Keells Galle", 300),
        ("Noodles", "Cargills Food City Galle", 290),
        ("Noodles", "Arpico Supercentre Galle", 310),
        ("Noodles", "Nimal Stores", 250),
        ("Noodles", "Fresh Mart Local Shop", 240),
    ]

    
    for product_name, shop_name, price in price_data:
        db.add(
            Price(
                product_id=product_map[product_name].id,
                shop_id=shop_map[shop_name].id,
                price_per_unit=price,
                source="manual_demo",
                available=True
            )
        )

    db.commit()

    # Recipe 1
    chicken_recipe = Recipe(
        name="Chicken Rice and Curry",
        meal_type="Dinner",
        serving_count=4,
        difficulty="Medium",
        cooking_time_minutes=60,
        description="A Sri Lankan dinner with rice, chicken curry, dhal curry, and coconut sambol."
    )
    db.add(chicken_recipe)
    db.commit()

    chicken_items = [
        ("Rice", 0.8),
        ("Chicken", 0.8),
        ("Dhal", 0.4),
        ("Coconut", 1),
        ("Onion", 0.25),
        ("Tomato", 0.25),
        ("Green Chili", 0.05),
        ("Curry Powder", 1),
    ]

    for product_name, quantity in chicken_items:
        db.add(
            RecipeItem(
                recipe_id=chicken_recipe.id,
                product_id=product_map[product_name].id,
                quantity=quantity,
                unit=product_map[product_name].unit
            )
        )

    chicken_steps = [
        "Wash and cook the rice.",
        "Prepare dhal curry using dhal, onion, green chili, and spices.",
        "Cook chicken curry with onion, tomato, curry powder, and spices.",
        "Prepare coconut sambol using coconut, onion, chili, and salt.",
        "Serve rice with chicken curry, dhal curry, and coconut sambol."
    ]

    for i, step in enumerate(chicken_steps, start=1):
        db.add(RecipeStep(recipe_id=chicken_recipe.id, step_number=i, instruction=step))

    # Recipe 2
    egg_recipe = Recipe(
        name="Egg Fried Rice",
        meal_type="Dinner",
        serving_count=4,
        difficulty="Easy",
        cooking_time_minutes=35,
        description="A simple and budget-friendly egg fried rice dinner."
    )
    db.add(egg_recipe)
    db.commit()

    egg_items = [
        ("Rice", 0.8),
        ("Egg", 6),
        ("Onion", 0.25),
        ("Carrot", 0.25),
        ("Beans", 0.25),
        ("Green Chili", 0.03),
    ]

    for product_name, quantity in egg_items:
        db.add(
            RecipeItem(
                recipe_id=egg_recipe.id,
                product_id=product_map[product_name].id,
                quantity=quantity,
                unit=product_map[product_name].unit
            )
        )

    egg_steps = [
        "Cook rice and let it cool slightly.",
        "Scramble the eggs in a pan.",
        "Fry onion, carrot, beans, and green chili.",
        "Add rice and mix well.",
        "Add eggs and season with salt and pepper."
    ]

    for i, step in enumerate(egg_steps, start=1):
        db.add(RecipeStep(recipe_id=egg_recipe.id, step_number=i, instruction=step))

    # Recipe 3
    soya_recipe = Recipe(
        name="Soya Meat Rice Meal",
        meal_type="Dinner",
        serving_count=4,
        difficulty="Easy",
        cooking_time_minutes=45,
        description="A low-cost vegetarian-style Sri Lankan rice meal using soya meat."
    )
    db.add(soya_recipe)
    db.commit()

    soya_items = [
        ("Rice", 0.8),
        ("Soya Meat", 2),
        ("Dhal", 0.3),
        ("Coconut", 1),
        ("Onion", 0.25),
        ("Tomato", 0.2),
        ("Curry Powder", 1),
    ]

    for product_name, quantity in soya_items:
        db.add(
            RecipeItem(
                recipe_id=soya_recipe.id,
                product_id=product_map[product_name].id,
                quantity=quantity,
                unit=product_map[product_name].unit
            )
        )

    soya_steps = [
        "Cook the rice.",
        "Soak soya meat in hot water and drain.",
        "Prepare soya meat curry with onion, tomato, and curry powder.",
        "Prepare dhal curry.",
        "Serve rice with soya meat curry and dhal curry."
    ]

    for i, step in enumerate(soya_steps, start=1):
        db.add(RecipeStep(recipe_id=soya_recipe.id, step_number=i, instruction=step))

    db.commit()

    # The feeds add the Galle pola, which the list above does not have.
    for feed in sorted((Path(__file__).parent / "data" / "demo_feeds").glob("*.csv")):
        import_price_csv(feed, source="demo_feed", db=db)

    db = SessionLocal()
    products = {product.name: product for product in db.query(Product)}
    for entry in json.loads((Path(__file__).parent / "data" / "recipes.json").read_text(encoding="utf-8")):
        db.add(Recipe(
            name=entry["name"],
            meal_type="Dinner",
            serving_count=4,
            difficulty=entry["difficulty"],
            cooking_time_minutes=entry["minutes"],
            description=entry["description"],
            items=[
                RecipeItem(product=products[food], quantity=amount, unit=products[food].unit)
                for food, amount in entry["ingredients"].items()
            ],
        ))
    db.commit()
    db.close()

    print("Database created and sample data inserted successfully!")


def has_data():
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        return db.query(Recipe).first() is not None


if __name__ == "__main__":
    # A server passes --if-empty, so a restart never wipes real prices.
    if "--if-empty" in sys.argv and has_data():
        print("The database already has data, so nothing was changed.")
    else:
        seed_database()
