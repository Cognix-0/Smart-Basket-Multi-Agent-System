"""Exam for the AI. Run from the project folder: python evals/run_evals.py
To use another set of messages, add its path: python evals/run_evals.py evals/new_messages.jsonl

Exam 1: does the app read a family's message correctly?
Exam 2: does the finished plan keep its promises?
Both are taken by the backup rules and by Gemini, so you can see if Gemini earns its place.
"""

import json
import os
import sys
import time
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agents.critic_agent import CLOSE_ENOUGH
from agents.supervisor_agent import ANSWER_LIMITS, run_supervisor
from agents.tools import FISH, cheapest_prices
from ai_service import ai_is_configured, fast_model, generate_text, planning_model
from database import SessionLocal
from graph.workflow import grocery_workflow

MESSAGES = Path(__file__).with_name("messages.jsonl")
FIELDS = ("people", "days", "budget", "avoid")
ENOUGH_FOR_PROTEIN = 350  # rupees for one person's dinner
PAUSE = 4  # seconds between Gemini calls, to stay under a per-minute limit

FAMILIES = [
    {"family_size": 4, "days": 4, "budget": 6000, "avoid_foods": []},
    {"family_size": 5, "days": 4, "budget": 6000, "avoid_foods": ["Chicken"]},
    {"family_size": 2, "days": 7, "budget": 4000, "avoid_foods": ["Egg"]},
    {"family_size": 6, "days": 3, "budget": 5000, "avoid_foods": ["Chicken", "Egg"]},
    {"family_size": 4, "days": 5, "budget": 3500, "avoid_foods": []},
    {"family_size": 4, "days": 4, "budget": 14000, "avoid_foods": []},
    {"family_size": 3, "days": 6, "budget": 6000, "avoid_foods": ["Chicken", *sorted(FISH)]},
]


def right_answers(case):
    """The label, except that a number the plan screen cannot accept must be asked for again."""
    answers = {"avoid": sorted(case.get("avoid", []))}
    for key, (low, high) in ANSWER_LIMITS.items():
        value = case.get(key)
        answers[key] = value if value and low <= value <= high else None
    return answers


def read_message(db, message):
    result = run_supervisor({"db": db, "user_request": message, "ask_missing": True})
    if result["intent"] == "ask":
        found = result["answers"]
    else:
        found = {"people": result["family_size"], "days": result["days"], "budget": result["budget"]}
    answers = {key: found.get(key) for key in ANSWER_LIMITS}
    return {**answers, "avoid": sorted(result["avoid_foods"])}, result["trace"][0]["ai_used"]


def broken_promises(family, result):
    if result.get("error"):
        return [f"no plan: {result['error']}"]
    plan = result["shopping_result"]
    meals = plan["meal_plan"]
    names = [meal["recipe"] for meal in meals]
    foods = {item["product_name"] for meal in meals for item in meal["ingredients"]}
    problems = []
    if sorted(meal["day"] for meal in meals) != list(range(1, family["days"] + 1)):
        problems.append("wrong number of dinners")
    if foods & set(family["avoid_foods"]):
        problems.append("uses a refused food")
    if plan["unavailable_items"]:
        problems.append(f"not sold: {plan['unavailable_items']}")
    if plan["total_estimated_cost"] > family["budget"] + CLOSE_ENOUGH:
        problems.append(f"Rs. {plan['total_estimated_cost'] - family['budget']:,.0f} over budget")
    if len(set(names)) < len(names):
        problems.append("repeats a dinner")

    rice_days = [meal for meal in meals if any(item["product_name"] == "Rice" for item in meal["ingredients"])]
    if len(rice_days) > (family["days"] + 1) // 2:
        problems.append(f"rice on {len(rice_days)} of {family['days']} days")
    money = family["budget"] / family["family_size"] / family["days"]
    for meal in meals:
        kinds = [dish["kind"] for dish in meal["dishes"]]
        if "Dinner" in kinds:
            continue
        if not {"Gravy", "Dry"} <= set(kinds):
            problems.append(f"{meal['recipe']} needs a gravy and a dry curry")
        if kinds.count("Protein") > 1:
            problems.append(f"{meal['recipe']} has two proteins")
        if money >= ENOUGH_FOR_PROTEIN and "Protein" not in kinds:
            problems.append(f"{meal['recipe']} has no protein, but there is money for it")
    return problems


def message_exam(db, messages, use_ai):
    cases = [json.loads(line) for line in messages.read_text(encoding="utf-8").splitlines() if line.strip()]
    marks = {field: 0 for field in FIELDS}
    perfect = marked = 0
    for number, case in enumerate(cases, 1):
        if use_ai and number % 5 == 0:
            print(f"  ...message {number} of {len(cases)}")
        try:
            got, ai_used = read_message(db, case["message"])
        except Exception as error:  # a crash is a wrong answer, whoever was meant to reply
            print(f"  CRASHED: {case['message']}\n         {error}")
            marked += 1
            continue
        if use_ai:
            time.sleep(PAUSE)
            if not ai_used:  # the rules answered instead, so this is not Gemini's mark
                print(f"  SKIPPED (Gemini did not answer): {case['message']}")
                continue
        want = right_answers(case)
        wrong = [field for field in FIELDS if got[field] != want[field]]
        marked += 1
        perfect += not wrong
        for field in FIELDS:
            marks[field] += field not in wrong
        if wrong:
            print(f"  WRONG: {case['message']}")
            for field in wrong:
                print(f"         {field}: should be {want[field]}, got {got[field]}")
    return {"answered": f"{marked}/{len(cases)}", "all correct": f"{perfect}/{marked}",
            **{field: f"{marks[field]}/{marked}" for field in FIELDS}}


def plan_exam(db, use_ai):
    good = marked = 0
    for family in FAMILIES:
        result = grocery_workflow.invoke({
            **family, "db": db, "app": True, "city": "Galle", "trace": [], "intent": "planning",
            "shopping_mode": "balanced",
            "user_request": f"Plan {family['days']} dinner(s) for {family['family_size']} people under Rs. {family['budget']:,}",
        })
        label = f"{family['family_size']} people, {family['days']} days, Rs. {family['budget']}, no {family['avoid_foods']}"
        if use_ai:
            time.sleep(PAUSE)
            if not result.get("planner_ai_used"):
                planner = [event["summary"] for event in result["trace"] if event["agent"] == "Meal Planner"]
                print(f"  SKIPPED (Gemini's plan was not used): {label}\n         {planner[-1]}")
                continue
        problems = broken_promises(family, result)
        marked += 1
        good += not problems
        if problems:
            print(f"  WRONG: {label}\n         {'; '.join(problems)}")
    return {"answered": f"{marked}/{len(FAMILIES)}", "all correct": f"{good}/{marked}"}


def main():
    sys.stdout.reconfigure(line_buffering=True)
    messages = Path(sys.argv[1]) if len(sys.argv) > 1 else MESSAGES
    db = SessionLocal()
    if not cheapest_prices(db):
        sys.exit("There are no prices yet. Run: python seed_data.py")

    scores = {}
    if not ai_is_configured():
        print("Gemini: no GEMINI_API_KEY in .env, so only the rules are tested.")
    else:
        print("Checking that Gemini answers. This can take a minute...")
        try:
            generate_text("Reply with the word ok.", system_instruction="Reply with one word.")
        except Exception as error:
            print(f"Gemini is NOT working, so only the rules are tested.\n{error}")
        else:
            print(f"Gemini works ({fast_model()} reads, {planning_model()} plans). Wait about 5 minutes for the tables.")
            scores["Gemini"] = message_exam(db, messages, True), plan_exam(db, True)

    with patch.dict(os.environ, {"GEMINI_API_KEY": ""}):
        print("\nBackup rules")
        scores["Rules"] = message_exam(db, messages, False), plan_exam(db, False)

    for number, title in enumerate(("EXAM 1: reading messages", "EXAM 2: keeping promises")):
        print(f"\n{title}\n{'':14}" + "".join(f"{name:>10}" for name in scores))
        for row in scores["Rules"][number]:
            print(f"{row:14}" + "".join(f"{score[number][row]:>10}" for score in scores.values()))


if __name__ == "__main__":
    main()
