import os
import tempfile
import unittest

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/test.db"  # never the live database or your own

from agents.conversation_agent import _extract_name, _extract_occupation
from agents.supervisor_agent import _heuristic_understanding


class ConversationLogicTests(unittest.TestCase):
    def test_name_and_occupation_are_not_confused(self):
        self.assertEqual(_extract_name("heloo i am manusha"), "Manusha")
        self.assertIsNone(_extract_name("i am an engineering student"))
        self.assertEqual(_extract_occupation("i am an engineering student"), "engineering student")

    def test_misspelled_budget_request_still_routes_to_planning(self):
        result = _heuristic_understanding({
            "user_request": "give me bidget fro 5v people for inder 4000",
        })
        self.assertEqual(result.intent, "planning")
        self.assertEqual(result.family_size, 5)
        self.assertEqual(result.budget, 4000)
        self.assertEqual(result.shopping_mode, "cheapest")

    def test_three_weeks_becomes_twenty_one_days(self):
        result = _heuristic_understanding({
            "user_request": "generate a meal plan for 3 weeks under 15000",
        })
        self.assertEqual(result.intent, "planning")
        self.assertEqual(result.days, 21)

    def test_five_dinners_becomes_five_days(self):
        result = _heuristic_understanding({
            "user_request": "Plan 5 cheap dinners for 4 under LKR 5,000",
        })
        self.assertEqual(result.intent, "planning")
        self.assertEqual(result.days, 5)

    def test_recipe_question_is_conversation_not_basket_planning(self):
        result = _heuristic_understanding({
            "user_request": "recipe for beef welington",
        })
        self.assertEqual(result.intent, "conversation")

    def test_casual_greeting_does_not_require_llm(self):
        result = _heuristic_understanding({"user_request": "hello mate"})
        self.assertEqual(result.intent, "greeting")


if __name__ == "__main__":
    unittest.main()
