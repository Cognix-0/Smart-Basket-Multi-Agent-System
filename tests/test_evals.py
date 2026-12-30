import json
import os
import tempfile
import unittest

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/test.db"  # never the live database or your own

from evals.run_evals import MESSAGES, broken_promises, right_answers

FAMILY = {"family_size": 4, "days": 2, "budget": 1000, "avoid_foods": ["Egg"]}


def plan(*meals, cost=900, not_sold=()):
    return {"shopping_result": {
        "meal_plan": [
            {"day": day, "recipe": name, "ingredients": [{"product_name": food}], "dishes": [{"name": name, "kind": kind}]}
            for day, name, food, kind in ((*meal, "Dinner")[:4] for meal in meals)
        ],
        "total_estimated_cost": cost,
        "unavailable_items": list(not_sold),
    }}


class MarkingTests(unittest.TestCase):
    def test_a_good_plan_passes_and_each_broken_promise_is_caught(self):
        good = (1, "Dhal curry", "Dhal"), (2, "Noodles", "Noodles")
        self.assertEqual(broken_promises(FAMILY, plan(*good)), [])
        self.assertEqual(broken_promises(FAMILY, plan(good[0])), ["wrong number of dinners"])
        self.assertEqual(broken_promises(FAMILY, plan(good[0], (2, "Egg curry", "Egg"))), ["uses a refused food"])
        self.assertEqual(broken_promises(FAMILY, plan(good[0], (2, "Dhal curry", "Dhal"))), ["repeats a dinner"])
        self.assertEqual(broken_promises(FAMILY, plan(*good, cost=1100)), [])  # up to Rs. 100 is close enough
        self.assertEqual(broken_promises(FAMILY, plan(*good, cost=1101)), ["Rs. 101 over budget"])
        self.assertEqual(broken_promises(FAMILY, plan(*good, not_sold=["Tofu"])), ["not sold: ['Tofu']"])
        self.assertEqual(broken_promises(FAMILY, plan(good[0], (2, "Rice and Dhal", "Rice", "Gravy"))), ["Rice and Dhal needs a gravy and a dry curry"])
        self.assertEqual(broken_promises(FAMILY, plan((1, "Fried Rice", "Rice"), (2, "Kiribath", "Rice"))), ["rice on 2 of 2 days"])

    def test_numbers_the_screen_cannot_accept_must_be_asked_for(self):
        self.assertEqual(right_answers({"people": 4, "days": 14, "avoid": ["Egg"]}),
                         {"people": 4, "days": None, "budget": None, "avoid": ["Egg"]})

    def test_every_message_has_valid_labels(self):
        for file in MESSAGES.parent.glob("*.jsonl"):
            for line in file.read_text(encoding="utf-8").splitlines():
                self.assertLessEqual(json.loads(line).keys(), {"message", "people", "days", "budget", "avoid"})


if __name__ == "__main__":
    unittest.main()
