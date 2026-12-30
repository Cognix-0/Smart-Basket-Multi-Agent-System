"""Exam for the recipe search. Run from the project folder: python evals/run_search.py

Does searching by meaning (embeddings) find better recipes than matching words?
It needs DATABASE_URL and GEMINI_API_KEY, and uses about 20 Gemini calls.
"""

import json
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agents import meal_planner_agent
from agents.recipe_search import closest_recipes
from agents.tools import cheapest_prices
from database import IS_POSTGRES, SessionLocal
from models import Recipe


def main():
    db = SessionLocal()
    recipes, prices = db.query(Recipe).all(), cheapest_prices(db)
    names = {recipe.name for recipe in recipes}
    cases = json.loads(Path(__file__).with_name("searches.json").read_text(encoding="utf-8"))
    for case in cases:
        unknown = set(case["right"]) - names
        if unknown:
            sys.exit(f"Not in the database: {unknown}. Run: python seed_data.py")

    def by_words(search):
        with patch.object(meal_planner_agent, "IS_POSTGRES", False):
            return meal_planner_agent._find_recipes(recipes, {"user_request": search}, prices)[:3]

    methods = {"Words": by_words}
    if IS_POSTGRES:
        methods["Meaning"] = lambda search: closest_recipes(search, recipes, 3)
    else:
        print("No DATABASE_URL, so only word search was tested.")

    first, top3 = dict.fromkeys(methods, 0), dict.fromkeys(methods, 0)
    for case in cases:
        print(f"\n{case['search']}")
        for method, find in methods.items():
            found = [recipe.name for recipe in find(case["search"])]
            first[method] += found[0] in case["right"]
            top3[method] += bool(set(found) & set(case["right"]))
            print(f"  {'ok   ' if found[0] in case['right'] else 'WRONG'} {method:8} {', '.join(found)}")

    print(f"\n{len(names)} recipes, {len(cases)} searches\n{'':22}" + "".join(f"{method:>9}" for method in methods))
    print(f"{'Right one is first':22}" + "".join(f"{score:>9}" for score in first.values()))
    print(f"{'Right one in top 3':22}" + "".join(f"{score:>9}" for score in top3.values()))


if __name__ == "__main__":
    main()
