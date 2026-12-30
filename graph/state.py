import operator
from typing import Annotated, Any, Dict, List, TypedDict


class AgentState(TypedDict, total=False):
    user_request: str
    intent: str
    budget: float
    family_size: int
    days: int
    shopping_mode: str
    city: str
    user_lat: float
    user_lng: float
    diet: str
    dietary_preferences: List[str]
    meal_types: List[str]
    conversation_history: List[Dict[str, Any]]
    memory: Dict[str, Any]
    memory_updates: Dict[str, Any]
    ai_used: bool
    ai_model: str
    planner_ai_used: bool
    planner_model: str
    db: Any
    meal_plan: List[Dict[str, Any]]
    retrieved_recipes: List[Dict[str, Any]]
    ingredients: List[Dict[str, Any]]
    shopping_result: Dict[str, Any]
    vendor_recommendations: List[Dict[str, Any]]
    total_cost: float
    reasoning: str
    meal_plan_reasoning: str
    assistant_response: str
    error: str
    # --- the plan screen: asking for missing answers and changing a saved plan ---
    app: bool                           # reply in short, everyday words
    ask_missing: bool                   # ask instead of filling in defaults
    answers: Dict[str, Any]
    missing: List[str]
    change: Dict[str, Any]              # a tapped change, already understood
    current_plan: Dict[str, Any]
    current_meals: List[Dict[str, Any]]
    replace_days: List[int]
    replaced_cost: float
    make_cheaper: bool
    avoid_foods: List[str]              # blocked in code for the whole plan
    avoid_once: List[str]               # blocked only in the dinner being replaced
    want_foods: List[str]
    max_attempts: int
    # --- agentic control loop ---
    attempts: int                       # planning passes already spent
    verdict: str                        # "accept" | "revise", set by the Critic
    critique: str                       # grounded revision instruction
    avoid_products: List[str]           # costly items the revision should drop
    best_result: Dict[str, Any]         # cheapest basket seen, never regresses
    tool_calls: Annotated[List[Dict[str, Any]], operator.add]
    trace: Annotated[List[Dict[str, Any]], operator.add]
