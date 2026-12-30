import json
import os
import tempfile
import unittest
from unittest.mock import patch

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/test.db"  # never the live database or your own
os.environ["GEMINI_API_KEY"] = ""  # these tests must never spend real AI calls

from fastapi.testclient import TestClient

import security
from agents import meal_planner_agent, plan_editor_agent, supervisor_agent
from agents.critic_agent import review_basket
from agents.tools import cheapest_prices, refused_foods
from database import SessionLocal
from main import app
from models import Recipe
from seed_data import seed_database

client = TestClient(app)
AMMA = {"X-Owner-Token": "amma-browser-token-1"}
STRANGER = {"X-Owner-Token": "stranger-browser-token-1"}
FAMILY = {"people": 4, "days": 4, "budget": 6000}


def ai_meals(*dinners):
    """Stand in for Gemini. Each dinner is a list of dish names."""
    return meal_planner_agent.MealPlanOutput(reasoning="", meal_plan=[{"day": 1, "dishes": dishes} for dishes in dinners])


class PlanTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Never reset a developer's own prices, only fill an empty database.
        if not client.get("/products").json():
            seed_database()

    def setUp(self):
        security._buckets.clear()

    def make(self, **body):
        response = client.post("/api/plans", json=body or FAMILY, headers=AMMA)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def change(self, plan, **body):
        response = client.post(f"/api/plans/{plan['id']}/change", json=body, headers=AMMA)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def assertAddsUp(self, plan):
        for shop in plan["shops"]:
            self.assertEqual(sum(item["cost"] for item in shop["items"]), shop["total"])
            for item in shop["items"]:
                if item["unit"] != "kg":
                    self.assertEqual(item["quantity"], int(item["quantity"]), item)
        self.assertEqual(sum(shop["total"] for shop in plan["shops"]), plan["total"])

    def test_every_family_size_adds_up(self):
        for people in (1, 3, 5, 20):
            for days in range(1, 8):
                security._buckets.clear()
                plan = self.make(people=people, days=days, budget=6000)
                self.assertEqual([meal["day"] for meal in plan["meals"]], list(range(1, days + 1)))
                self.assertAddsUp(plan)

    def test_typed_message_makes_a_plan(self):
        plan = self.make(message="Dinner for 5, 4 days, Rs. 6,000, no chicken")
        self.assertEqual(plan["answers"], {"people": 5, "days": 4, "budget": 6000})
        self.assertEqual(plan["avoid"], ["Chicken"])
        self.assertFalse(any("Chicken" in meal["foods"] for meal in plan["meals"]))

    def test_missing_answers_are_asked_for_not_guessed(self):
        self.assertEqual(self.make(message="dinner for 3 days")["missing"], ["people", "budget"])
        self.assertEqual(self.make(message="hello")["missing"], ["people", "days", "budget"])
        # More days than the screen can plan is asked again, not quietly cut to 7.
        self.assertEqual(self.make(message="6 people 9 days 12000")["missing"], ["days"])

    def test_swap_changes_only_that_day(self):
        plan = self.make()
        after = self.change(plan, day=2)
        changed = [old["day"] for old, new in zip(plan["meals"], after["meals"]) if old["name"] != new["name"]]
        self.assertEqual(changed, [2])
        self.assertAddsUp(after)

    def test_refused_food_never_comes_back(self):
        plan = self.change(self.make(people=4, days=7, budget=9000), avoid="Chicken")
        for body in ({"avoid": "Egg"}, {"cheaper": True}, {"day": 1}, {"day": 5}, {"message": "change " + plan["meals"][3]["day_name"]}):
            plan = self.change(plan, **body)
            self.assertFalse(any("Chicken" in meal["foods"] for meal in plan["meals"]), body)
        self.assertEqual(plan["avoid"], ["Chicken", "Egg"])

    def test_refused_food_can_be_asked_for_again(self):
        plan = self.change(self.make(), avoid="Chicken")
        plan = self.change(plan, message="ok add chicken")
        self.assertTrue(any("Chicken" in meal["foods"] for meal in plan["meals"]))
        self.assertEqual(plan["avoid"], [])

    def test_impossible_change_keeps_the_plan(self):
        plan = self.make()
        after = self.change(plan, message="no rice, noodles, bread, pasta, wheat flour, rice flour, green gram or chickpeas")
        self.assertEqual(after["meals"], plan["meals"])
        self.assertIn("no other dinner", after["reply"])

    def test_cheaper_never_costs_more(self):
        plan = self.make(people=6, days=7, budget=5000)
        for _ in range(8):
            after = self.change(plan, cheaper=True)
            self.assertLessEqual(after["total"], plan["total"])
            plan = after

    def test_ai_dinner_with_a_refused_food_is_thrown_away(self):
        plan = self.change(self.make(), avoid="Chicken")
        sneaky = ai_meals(["Chicken Curry", "Parippu Curry"])
        with patch.object(meal_planner_agent, "generate_structured", return_value=sneaky):
            after = self.change(plan, day=1)
        self.assertFalse(any("Chicken" in meal["foods"] for meal in after["meals"]))

    def test_good_ai_dinner_is_used(self):
        plan = self.make()
        new = ai_meals(["Vegetable Soup with Bread"])
        read = plan_editor_agent.PlanChange(days=[3])
        with patch.object(meal_planner_agent, "generate_structured", return_value=new), \
                patch.object(plan_editor_agent, "generate_structured", return_value=read):
            after = self.change(plan, message="badadata wena kema ekak")
        self.assertEqual(after["meals"][2]["name"], "Vegetable Soup with Bread")
        self.assertIn("is now Vegetable Soup with Bread", after["reply"])

    def rice_dinners(self, plan):
        return [meal for meal in plan["meals"] if meal["name"].startswith("Rice and ")]

    def test_rice_comes_with_two_dishes_and_not_every_day(self):
        for people, days, budget in ((4, 5, 3500), (4, 4, 6000), (2, 7, 9000), (6, 3, 20000)):
            for _ in range(5):
                security._buckets.clear()
                plan = self.make(people=people, days=days, budget=budget)
                self.assertLessEqual(sum("Rice" in meal["foods"] for meal in plan["meals"]), (days + 1) // 2)
                self.assertEqual(len({meal["name"] for meal in plan["meals"]}), days)
                self.assertTrue(all(meal["description"].startswith("With ") for meal in self.rice_dinners(plan)))

    def test_refusing_rice_refuses_every_curry(self):
        plan = self.make(message="4 people, 4 days, 6000, no rice")
        self.assertFalse(any("Rice" in meal["foods"] for meal in plan["meals"]))

    def test_more_money_means_more_curries_and_papadam(self):
        poor, rich = self.make(people=4, days=2, budget=1300), self.make(people=4, days=2, budget=12000)
        self.assertNotIn("Papadam", str(poor))
        typed = self.make(message="4 people, 2 days, 12000 rupees")
        self.assertIn("Papadam", self.rice_dinners(typed)[0]["description"])
        self.assertIn("Papadam", self.rice_dinners(rich)[0]["description"])
        self.assertEqual(self.rice_dinners(rich)[0]["description"].count(","), 3)

    def test_ai_choices_that_break_a_rule_are_repaired(self):
        chosen = ai_meals(["Fish Curry"], ["Chicken Curry", "Fish Curry", "Okra Curry"], ["Egg Curry", "Brinjal Moju"], ["Moon Cheese"])
        with patch.object(meal_planner_agent, "generate_structured", return_value=chosen):
            plan = self.make(people=4, days=4, budget=9000)
        rice = {meal["name"]: meal for meal in self.rice_dinners(plan)}
        self.assertEqual(set(rice), {"Rice and Fish Curry", "Rice and Chicken Curry"})  # the third rice day was replaced
        self.assertIn("With ", rice["Rice and Fish Curry"]["description"])  # a lonely curry got a partner
        self.assertNotIn("Fish", rice["Rice and Chicken Curry"]["foods"])  # never two proteins
        self.assertAddsUp(plan)

    def test_impossible_budget_gets_a_warning_and_the_cheapest_balanced_plan(self):
        with patch.object(meal_planner_agent, "generate_structured") as gemini:
            plan = self.make(people=5, days=5, budget=800)
        gemini.assert_not_called()
        self.assertIn("Rs. 800 is not enough to feed 5 people for 5 days", plan["reply"])
        self.assertIn(f"about Rs. {plan['total']:,}", plan["reply"])
        self.assertEqual(len({meal["name"] for meal in plan["meals"]}), 5)
        for meal in plan["meals"]:
            for group in (meal_planner_agent.STAPLES, meal_planner_agent.PROTEINS, meal_planner_agent.VEGETABLES):
                self.assertTrue(group & set(meal["foods"]), meal)
        self.assertNotIn("not enough", self.make(people=5, days=5, budget=8000)["reply"])

    def test_curries_on_one_plate_go_together(self):
        with SessionLocal() as db:
            menu = db.query(Recipe).all()
            for names in (["Okra Curry", "Tempered Okra"], ["Carrot Sambol"], ["Fish Curry", "Kiri Ala Curry", "Tempered Potato"]):
                plate = meal_planner_agent._serve(names, menu)
                self.assertLessEqual({"Gravy", "Dry"}, {dish.meal_type for dish in plate}, names)
                self.assertFalse([dish.name for dish in plate if meal_planner_agent._alike(dish, [d for d in plate if d is not dish])], names)

    def test_every_food_a_dish_needs_is_sold(self):
        with SessionLocal() as db:
            sold = cheapest_prices(db)
            self.assertFalse({i.product.name for r in db.query(Recipe) for i in r.items} - sold.keys())

    def test_plan_survives_a_refresh_and_stays_private(self):
        plan = self.change(self.make(), day=1)
        self.assertEqual(client.get(f"/api/plans/{plan['id']}", headers=AMMA).json(), plan)
        self.assertEqual(client.get(f"/api/plans/{plan['id']}", headers=STRANGER).status_code, 404)
        self.assertEqual(client.post(f"/api/plans/{plan['id']}/change", json={"day": 1}, headers=STRANGER).status_code, 404)

    def test_bad_answers_are_refused(self):
        for body in ({"people": 0, "days": 4, "budget": 6000}, {"people": 4, "days": 8, "budget": 6000}, {"people": 4}, {}):
            self.assertEqual(client.post("/api/plans", json=body, headers=AMMA).status_code, 422, body)

    def test_visitors_do_not_see_ai_errors(self):
        self.assertNotIn("GEMINI", json.dumps(self.make()))

    def test_refusing_one_food_does_not_refuse_the_next(self):
        names = ["Beans", "Chicken", "Egg", "Tomato"]
        self.assertEqual(refused_foods("no chicken but egg is ok", names), ["Chicken"])
        self.assertEqual(refused_foods("my son is allergic to eggs and tomatoes", names), ["Egg", "Tomato"])
        self.assertEqual(refused_foods("add chicken", names), [])
        self.assertEqual(refused_foods("don't forget the eggs", names), [])
        self.assertEqual(refused_foods("don't forget the eggs, but no chicken", names), ["Chicken"])
        self.assertEqual(refused_foods("don't forget her egg allergy", names), ["Egg"])

    def test_no_fish_and_vegetarian_cover_every_kind_of_fish(self):
        with SessionLocal() as db:
            for message in ("vegetarian dinner for 4 people, 2 days, 5000", "4 people, 2 days, 5000, no fish"):
                refused = supervisor_agent.run_supervisor({"db": db, "user_request": message, "ask_missing": True})["avoid_foods"]
                self.assertLessEqual({"Fish", "Canned Fish", "Dried Sprats", "Dried Fish"}, set(refused), message)
            recipes = db.query(Recipe).all()
            found = meal_planner_agent._find_recipes(recipes, {"user_request": "fish", "avoid_foods": ["Fish"]}, {})
            self.assertFalse([r.name for r in found if {i.product.name for i in r.items} & {"Fish", "Canned Fish", "Dried Sprats", "Dried Fish"}])

    def test_recipe_search_drops_refused_foods_and_survives_without_ai(self):
        with SessionLocal() as db:
            recipes = db.query(Recipe).all()
            find = lambda **state: [r.name for r in meal_planner_agent._find_recipes(recipes, state, {})]
            self.assertIn("Egg", find(user_request="something with egg")[0])
            self.assertNotIn("Egg Fried Rice", find(user_request="something with egg", avoid_foods=["Egg"]))
            with patch.object(meal_planner_agent, "IS_POSTGRES", True), \
                    patch.object(meal_planner_agent, "closest_recipes", side_effect=RuntimeError("AI is down")):
                self.assertIn("Egg", find(user_request="something with egg")[0])

    def test_rules_do_not_fill_in_what_the_ai_left_empty(self):
        read = supervisor_agent.RequestUnderstanding(intent="planning", days=5, budget=15000, reasoning="")
        with patch.object(supervisor_agent, "generate_structured", return_value=read):
            asked = client.post("/api/plans", json={"message": "for 15,000 rupees plan 5 days"}, headers=AMMA).json()
        self.assertEqual(asked["missing"], ["people"])


class CriticTests(unittest.TestCase):
    def test_last_try_hands_on_the_cheapest_basket(self):
        cheap = {"total_estimated_cost": 7000, "budget": 5000}
        dear = {"total_estimated_cost": 9000, "budget": 5000}
        final = review_basket({"shopping_result": dear, "best_result": cheap, "attempts": 2})
        self.assertIs(final["shopping_result"], cheap)


if __name__ == "__main__":
    unittest.main()
