from langgraph.graph import END, START, StateGraph

from agents.basket_optimizer_agent import optimize_basket
from agents.conversation_agent import respond_conversationally
from agents.critic_agent import review_basket
from agents.ingredient_agent import parse_ingredients
from agents.meal_planner_agent import plan_meals
from agents.response_agent import compose_response
from agents.supervisor_agent import run_supervisor
from agents.vendor_recommendation_agent import recommend_vendors
from graph.state import AgentState


def route_after_supervisor(state: AgentState) -> str:
    return "planning" if state.get("intent") == "planning" else "conversation"


def route_after_critic(state: AgentState) -> str:
    """Send the graph back to planning when the Critic rejected the basket.

    The Critic itself enforces the attempt cap, so this edge can never loop
    forever: once attempts are exhausted it always returns "accept".
    """
    return "revise" if state.get("verdict") == "revise" else "accept"


def create_workflow():
    workflow = StateGraph(AgentState)
    workflow.add_node("supervisor", run_supervisor)
    workflow.add_node("conversation_agent", respond_conversationally)
    workflow.add_node("meal_planner", plan_meals)
    workflow.add_node("ingredient_parser", parse_ingredients)
    workflow.add_node("basket_optimizer", optimize_basket)
    workflow.add_node("vendor_recommender", recommend_vendors)
    workflow.add_node("critic", review_basket)
    workflow.add_node("response_composer", compose_response)

    workflow.add_edge(START, "supervisor")
    workflow.add_conditional_edges(
        "supervisor",
        route_after_supervisor,
        {"planning": "meal_planner", "conversation": "conversation_agent"},
    )
    workflow.add_edge("conversation_agent", END)
    workflow.add_edge("meal_planner", "ingredient_parser")
    workflow.add_edge("ingredient_parser", "basket_optimizer")
    # Plan -> cost it -> judge it. If the basket misses the budget the Critic
    # sends it back to the Meal Planner with a concrete critique; otherwise it
    # proceeds to the vendor route and the final answer.
    workflow.add_edge("basket_optimizer", "critic")
    workflow.add_conditional_edges(
        "critic",
        route_after_critic,
        {"revise": "meal_planner", "accept": "vendor_recommender"},
    )
    workflow.add_edge("vendor_recommender", "response_composer")
    workflow.add_edge("response_composer", END)
    # recursion_limit guards against any future edge that forgets its own cap.
    return workflow.compile().with_config({"recursion_limit": 40})


grocery_workflow = create_workflow()
