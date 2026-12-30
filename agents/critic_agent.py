"""Critic Agent: decides whether the basket is good enough, or must be redone.

This is what turns the pipeline into an agent. Instead of reporting
"over budget" and stopping, the critic measures the finished basket against
the goal and, when it misses, calls catalog tools to work out a concrete,
grounded revision instruction and sends the graph back to the Meal Planner.

Hard caps keep the loop safe: at most MAX_ATTEMPTS planning passes, and the
best basket seen so far is kept so a revision can never make things worse.
"""

import time
from typing import Any, Dict

from ai_service import ai_is_configured, fast_model
from agents.tools import make_catalog_tools

MAX_ATTEMPTS = 3
# Treat a basket within this fraction over budget as close enough to accept
# rather than burn another planning pass on it.
TOLERANCE = 0.02


def _costliest_lines(result: Dict[str, Any], limit: int = 3) -> list[dict]:
    lines = [
        {"product": item["product"], "cost": item["item_cost"], "quantity": item["quantity"], "unit": item["unit"]}
        for shop in result.get("shopping_plan", [])
        for item in shop.get("items", [])
    ]
    lines.sort(key=lambda row: row["cost"], reverse=True)
    return lines[:limit]


def _tool_grounded_advice(state: Dict[str, Any], result: Dict[str, Any], overshoot: float,
                          tool_calls: list) -> str | None:
    """Ask Gemini to propose swaps, letting it query real catalog prices."""
    if not ai_is_configured():
        return None
    try:
        from google.genai import types
        from ai_service import _client

        tools = make_catalog_tools(state["db"], tool_calls)
        expensive = _costliest_lines(result, limit=4)
        prompt = (
            f"A Sri Lankan grocery basket costs Rs. {result['total_estimated_cost']:,.0f} "
            f"but the budget is Rs. {result['budget']:,.0f}, so it is Rs. {overshoot:,.0f} over.\n"
            f"The costliest lines are: {expensive}.\n"
            f"Dietary preferences: {state.get('dietary_preferences', []) or 'none'}.\n\n"
            "Use the tools to check real catalog prices and find cheaper replacements. "
            "Then reply with 2-4 short imperative instructions for the meal planner, "
            "naming exact catalog product names. Do not invent products or prices."
        )
        # The SDK recommends driving automatic function calling through a chat
        # session rather than models.generate_content.
        # One message plus up to maximum_remote_calls tool round trips.
        chat = _client(calls=7).chats.create(
            model=fast_model(),
            config=types.GenerateContentConfig(
                system_instruction=(
                    "You are the Critic Agent for a grocery planner. You verify baskets against "
                    "a budget and prescribe concrete, catalog-grounded fixes. Be terse and specific."
                ),
                temperature=0.2,
                max_output_tokens=600,
                tools=tools,
                automatic_function_calling=types.AutomaticFunctionCallingConfig(
                    maximum_remote_calls=6,
                ),
                http_options=types.HttpOptions(timeout=30000),
            ),
        )
        response = chat.send_message(prompt)
        return response.text.strip() if response.text else None
    except Exception:
        # Advice is best-effort; the deterministic critique below still works.
        return None


def _offline_critique(result: Dict[str, Any], overshoot: float, state: Dict[str, Any]) -> str:
    """Deterministic fallback so the loop works with no AI at all."""
    expensive = _costliest_lines(result, limit=2)
    db = state["db"]
    hints = []
    _, _, find_cheaper_substitute = make_catalog_tools(db, [])
    for line in expensive:
        swap = find_cheaper_substitute(line["product"])
        options = swap.get("cheaper_options") if swap.get("found") else None
        if options:
            hints.append(f"Replace {line['product']} with {options[0]['product_name']}")
    if not hints:
        hints.append("Reduce portion sizes and drop the most expensive garnish")
    return (
        f"The basket is Rs. {overshoot:,.0f} over budget. " + "; ".join(hints) +
        ". Keep the same number of meals and stay within the catalog."
    )


def review_basket(state: Dict[str, Any]) -> Dict[str, Any]:
    started = time.perf_counter()
    result = state.get("shopping_result")
    attempts = state.get("attempts", 0)
    tool_calls: list[dict] = []

    # Nothing to judge (upstream failure) - let the graph finish.
    if state.get("error") or not result:
        return {
            "verdict": "accept",
            "trace": [{"agent": "Critic", "status": "skipped",
                       "summary": "No basket to review.", "duration_ms": 0}],
        }

    budget = result.get("budget") or 0.0
    total = result.get("total_estimated_cost") or 0.0
    overshoot = total - budget

    # Always remember the cheapest basket seen, so a later pass cannot regress.
    best = state.get("best_result")
    best_update = {}
    if best is None or total < (best.get("total_estimated_cost") or float("inf")):
        best_update = {"best_result": result}

    within = overshoot <= max(0.0, budget * TOLERANCE)
    exhausted = attempts >= state.get("max_attempts", MAX_ATTEMPTS) - 1

    if within or exhausted:
        verdict = "accept"
        if within:
            summary = (
                f"Accepted at Rs. {total:,.2f} against a Rs. {budget:,.0f} budget "
                f"after {attempts + 1} planning pass(es)."
            )
        else:
            summary = (
                f"Stopped after {attempts + 1} pass(es); still Rs. {overshoot:,.0f} over budget. "
                "Returning the cheapest basket found."
            )
        duration = int((time.perf_counter() - started) * 1000)
        return {
            "verdict": verdict,
            # Hand on the basket this summary talks about, not just the last one tried.
            "shopping_result": result if within or best_update else best,
            **best_update,
            "trace": [{"agent": "Critic", "status": "completed", "summary": summary,
                       "duration_ms": duration, "ai_used": False}],
        }

    # Over budget and passes remain: build a grounded revision instruction.
    advice = _tool_grounded_advice(state, result, overshoot, tool_calls)
    ai_used = advice is not None
    critique = advice or _offline_critique(result, overshoot, state)

    avoid = sorted({line["product"] for line in _costliest_lines(result, limit=2)})
    duration = int((time.perf_counter() - started) * 1000)
    summary = (
        f"Rejected: Rs. {total:,.2f} exceeds the Rs. {budget:,.0f} budget by Rs. {overshoot:,.0f}. "
        f"Requesting revision {attempts + 2} of {MAX_ATTEMPTS}"
        + (f" using {len(tool_calls)} catalog tool call(s)." if tool_calls else ".")
    )
    return {
        "verdict": "revise",
        "attempts": attempts + 1,
        "critique": critique,
        "avoid_products": avoid,
        "tool_calls": tool_calls,
        **best_update,
        "trace": [{"agent": "Critic", "status": "completed", "summary": summary,
                   "duration_ms": duration, "ai_used": ai_used}],
    }
