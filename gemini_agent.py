import json
import os
from dotenv import load_dotenv

load_dotenv()


def create_fallback_report(plan_data: dict) -> str:
    """
    This report is used if Gemini API key is missing or Gemini fails.
    So our project still works during demo.
    """

    recipe = plan_data["recipe"]
    shopping_plan = plan_data["shopping_plan"]

    lines = []

    lines.append(f"SMART GROCERY AI REPORT")
    lines.append("")
    lines.append(f"Dinner Plan: {recipe['name']}")
    lines.append(f"Meal Type: {recipe['meal_type']}")
    lines.append(f"People Count: {recipe['requested_people_count']}")
    lines.append(f"Selected Mode: {plan_data['mode'].title()}")
    lines.append(f"City: {plan_data['city']}")
    lines.append("")
    lines.append(f"Mode Explanation: {plan_data['mode_explanation']}")
    lines.append("")
    lines.append("Shopping Plan:")

    for shop in shopping_plan:
        lines.append(f"\n{shop['shop_name']} - Rs. {shop['shop_total']}")
        for item in shop["items"]:
            lines.append(
    f"- {item['product']}: {item['quantity']} {item['unit']} "
    f"at Rs. {item['price_per_unit']} = Rs. {item['item_cost']} "
    f"(source: {item.get('source', 'unknown')}, updated: {item.get('updated_at', 'unknown')})"
)
    lines.append("")
    lines.append(f"Total Estimated Cost: Rs. {plan_data['total_estimated_cost']}")
    lines.append(f"Budget: Rs. {plan_data['budget']}")
    lines.append(f"Remaining Budget: Rs. {plan_data['remaining_budget']}")

    if plan_data["within_budget"]:
        lines.append("Budget Status: This plan is within your budget.")
    else:
        lines.append("Budget Status: This plan is above your budget.")

    lines.append("")
    lines.append("Cooking Steps:")

    for step in recipe["steps"]:
        lines.append(f"{step['step_number']}. {step['instruction']}")

    return "\n".join(lines)


def generate_ai_report(plan_data: dict) -> str:
    """
    Gemini creates a clean human-friendly report.
    Important: Gemini must use only the calculated data from our backend.
    """

    api_key = os.getenv("GEMINI_API_KEY")
    model_name = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")

    if not api_key or api_key == "PASTE_YOUR_GEMINI_API_KEY_HERE":
        return create_fallback_report(plan_data)

    prompt = f"""
You are Smart Grocery AI, a Sri Lankan grocery planning assistant.

Your task:
Generate a clear, friendly, detailed grocery and recipe report for the user.

VERY IMPORTANT RULES:
1. Use ONLY the data provided in the JSON.
2. Do NOT invent new prices.
3. Do NOT invent shops.
4. Do NOT say you checked live prices.
5. Mention that prices are estimated from available database data.
6. Keep the report practical for a Sri Lankan household.
7. Use simple English.

Report should include:
- Short summary
- Recipe selected
- Why this shopping mode was chosen
- Shopping list grouped by shop
- Price source and last updated time when available
- Total estimated cost
- Remaining budget
- Whether it is within budget
- Cooking steps
- One useful saving tip

When explaining prices, mention that prices come from the available database data.
If the source is "shop_owner", explain that this price was updated by a shop owner.
If the source is "manual_demo", explain that it is demo/sample data.

PLAN DATA JSON:
{json.dumps(plan_data, indent=2)}
"""

    try:
        from google import genai

        client = genai.Client(api_key=api_key)

        response = client.models.generate_content(
            model=model_name,
            contents=prompt
        )

        return response.text

    except Exception:
        return (
            "Note: AI enhanced writing is temporarily unavailable, so a system-generated report is shown.\n\n"
            + create_fallback_report(plan_data)
        )