"""Catalog tools the agent may call on its own.

Each factory binds a live SQLAlchemy session and returns a plain function with
a typed signature and docstring, which google-genai turns into a tool
declaration via automatic function calling.

Every tool reads only from the SQL catalog. The model never supplies a price,
so a hijacked or hallucinating model cannot invent one.
"""

import re
from typing import Any, Callable

from sqlalchemy import func

from models import Price, Product, Shop


# Products that can stand in for each other nutritionally, even across
# catalog categories. Chicken and Soya Meat sit in different categories but
# are the swap that actually rescues an over-budget Sri Lankan basket.
SWAP_GROUPS = [
    {"Chicken", "Soya Meat", "Egg", "Dhal"},          # proteins
    {"Rice", "Noodles"},                               # staples
    {"Potato", "Carrot", "Beans", "Tomato", "Onion"},  # vegetables
]


# shortcut: named by hand, so add new kinds of meat or fish here before a shop sells them.
FISH = {"Fish", "Canned Fish", "Dried Sprats", "Dried Fish"}


def with_all_fish(foods) -> set[str]:
    """A family that refuses fish also refuses sprats and canned fish."""
    foods = set(foods)
    return foods | FISH if "Fish" in foods else foods


def cheapest_prices(db) -> dict[str, float]:
    """Lowest available price of every product a shop sells right now."""
    rows = (
        db.query(Product.name, func.min(Price.price_per_unit))
        .join(Price, Price.product_id == Product.id)
        .filter(Price.available == True)  # noqa: E712
        .group_by(Product.name)
    )
    return {name: price for name, price in rows}


def foods_in(text: str, names) -> list[str]:
    """Catalog foods named in a message, singular or plural."""
    lowered = text.lower()
    return [
        name for name in names
        if re.search(rf"\b{re.escape(name.lower().removesuffix('s'))}(?:e?s)?\b", lowered)
    ]


def refused_foods(text: str, names) -> list[str]:
    """Catalog foods a message asks to leave out, such as "no chicken or egg"."""
    # "Don't forget the eggs" asks for eggs, but "don't forget her egg allergy" does not.
    clauses = re.findall(
        r"\b(?:no|not|without|avoid|skip|less|hates?|allergic|allergy|do(?:es)?n'?t|cannot|can'?t)\b(?!\s+forget\b(?!.*allerg))(.*?)(?=\b(?:but|with|want|add)\b|[.;]|$)",
        text.lower(),
    )
    return foods_in(" ".join(clauses), names)


def _swap_candidates(db, product: Product) -> list[Product]:
    """Same category, plus any explicit nutritional swap group it belongs to."""
    names: set[str] = set()
    for group in SWAP_GROUPS:
        if product.name in group:
            names |= group
    names.discard(product.name)

    peers = {
        peer.id: peer
        for peer in db.query(Product).filter(Product.category == product.category).all()
        if peer.id != product.id
    }
    if names:
        for peer in db.query(Product).filter(Product.name.in_(names)).all():
            if peer.id != product.id:
                peers[peer.id] = peer
    return list(peers.values())


def _cheapest_row(db, product: Product):
    return (
        db.query(Price, Shop)
        .join(Shop, Price.shop_id == Shop.id)
        .filter(Price.product_id == product.id, Price.available == True)  # noqa: E712
        .order_by(Price.price_per_unit.asc())
        .first()
    )


def make_catalog_tools(db, calls: list[dict[str, Any]]) -> list[Callable]:
    """Build the tool set. `calls` is appended to for the agent trace."""

    def search_catalog(keyword: str) -> dict:
        """Search the grocery catalog for products matching a keyword.

        Args:
            keyword: Part of a product name, for example "rice" or "chicken".

        Returns:
            Matching products with their unit and cheapest available price.
        """
        rows = (
            db.query(Product)
            .filter(Product.name.ilike(f"%{keyword.strip()}%"))
            .order_by(Product.name)
            .limit(12)
            .all()
        )
        results = []
        for product in rows:
            found = _cheapest_row(db, product)
            results.append({
                "product_name": product.name,
                "category": product.category,
                "unit": product.unit,
                "cheapest_price": round(found[0].price_per_unit, 2) if found else None,
                "cheapest_vendor": found[1].name if found else None,
            })
        calls.append({"tool": "search_catalog", "args": {"keyword": keyword}, "hits": len(results)})
        return {"matches": results}

    def get_cheapest_price(product_name: str) -> dict:
        """Get the cheapest available price for one exact catalog product.

        Args:
            product_name: Exact product name as it appears in the catalog.

        Returns:
            The lowest price per unit and the vendor offering it.
        """
        product = db.query(Product).filter(Product.name.ilike(product_name.strip())).first()
        if not product:
            calls.append({"tool": "get_cheapest_price", "args": {"product_name": product_name}, "hits": 0})
            return {"found": False, "reason": f"{product_name} is not in the catalog."}
        found = _cheapest_row(db, product)
        calls.append({"tool": "get_cheapest_price", "args": {"product_name": product_name}, "hits": 1 if found else 0})
        if not found:
            return {"found": False, "reason": f"{product.name} has no available price."}
        return {
            "found": True,
            "product_name": product.name,
            "unit": product.unit,
            "price_per_unit": round(found[0].price_per_unit, 2),
            "vendor": found[1].name,
        }

    def find_cheaper_substitute(product_name: str, max_results: int = 5) -> dict:
        """Find cheaper products that can replace the given product.

        Searches the same catalog category plus known nutritional swaps, so a
        costly protein can be replaced by a cheaper one from another category.

        Use this when a basket is over budget and an ingredient must be swapped.

        Args:
            product_name: Exact catalog name of the product to replace.
            max_results: How many cheaper alternatives to return.

        Returns:
            Cheaper same-category products, cheapest first.
        """
        product = db.query(Product).filter(Product.name.ilike(product_name.strip())).first()
        if not product:
            calls.append({"tool": "find_cheaper_substitute", "args": {"product_name": product_name}, "hits": 0})
            return {"found": False, "reason": f"{product_name} is not in the catalog."}
        current = _cheapest_row(db, product)
        if not current:
            calls.append({"tool": "find_cheaper_substitute", "args": {"product_name": product_name}, "hits": 0})
            return {"found": False, "reason": f"{product.name} has no available price."}
        current_price = current[0].price_per_unit

        peers = _swap_candidates(db, product)
        options = []
        for peer in peers:
            found = _cheapest_row(db, peer)
            if found and found[0].price_per_unit < current_price:
                options.append({
                    "product_name": peer.name,
                    "unit": peer.unit,
                    "price_per_unit": round(found[0].price_per_unit, 2),
                    "vendor": found[1].name,
                    "saves_per_unit": round(current_price - found[0].price_per_unit, 2),
                })
        options.sort(key=lambda item: item["price_per_unit"])
        options = options[:max(1, min(int(max_results), 10))]
        calls.append({
            "tool": "find_cheaper_substitute",
            "args": {"product_name": product_name},
            "hits": len(options),
        })
        return {
            "found": True,
            "replacing": product.name,
            "current_price_per_unit": round(current_price, 2),
            "category": product.category,
            "cheaper_options": options,
        }

    return [search_catalog, get_cheapest_price, find_cheaper_substitute]
