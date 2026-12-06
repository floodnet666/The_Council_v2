import os
from typing import Literal
import aiosqlite
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.graph import END, StateGraph
from opentelemetry import trace

from agents.analyst_agent import AnalystAgent
from agents.designer_agent import DesignerAgent
from agents.general_agent import GeneralAgent
from agents.librarian_agent import LibrarianAgent
from agents.reporting_agent import ReportingAgent
from agents.router_agent import RouterAgent
from engines.data_engine import DataEngine
from engines.memory_engine import memory_engine
from utils.language_utils import detect_language
from utils.logging_config import logger
from .state import AgentState

tracer = trace.get_tracer(__name__)

data_engine = DataEngine()
router_agent = RouterAgent()
analyst_agent = AnalystAgent(data_engine)
designer_agent = DesignerAgent(data_engine)
librarian_agent = LibrarianAgent()
general_agent = GeneralAgent()
reporting_agent = ReportingAgent(data_engine)

_checkpointer = None
_db_conn = None


def seed_default_memory() -> None:
    """Seed basic documentation into MemoryEngine during lifespan startup (never at import time)."""
    polars_kb_path = os.path.join("data", "faiss_index.bin")
    if os.path.exists(polars_kb_path):
        logger.info("Using Polars Knowledge Base from data/")
    else:
        memory_engine.add_documents([
            "The Council routes queries to specialized deterministic and analytical agents.",
            "Analyst Agent compiles natural language into typed QueryPlan IR executed natively in Polars.",
            "Librarian Agent searches the FAISS knowledge base.",
            "Designer Agent maps Polars results to Plotly ChartSchema.",
            "The Dark-Data theme is required for the UI.",
        ])


def _latest_human_message(messages) -> str:
    for m in reversed(messages):
        if isinstance(m, HumanMessage):
            return str(m.content)
    return str(messages[-1].content) if messages else ""


async def router_node(state: AgentState):
    with tracer.start_as_current_span("router_node"):
        user_text = _latest_human_message(state.get("messages", []))
        lang = detect_language(user_text)
        logger.info(f"Routing message (lang={lang}): {user_text[:50]}...")

        intent = await router_agent.route(user_text, {})
        logger.info(f"Router decision: {intent}")

        if intent == "designer":
            return {"next_node": "analyst", "wants_chart": True, "language": lang}
        return {"next_node": intent, "wants_chart": False, "language": lang}


async def analyst_node(state: AgentState):
    with tracer.start_as_current_span("analyst_node"):
        file_path = state.get("active_file")
        messages = list(state.get("messages", []))
        current_input = _latest_human_message(messages)
        lang = state.get("language") or detect_language(current_input)

        supervisor_feedback = ""
        if messages and isinstance(messages[-1], SystemMessage):
            supervisor_feedback = str(messages[-1].content)

        return await analyst_agent.run(
            current_input,
            file_path,
            wants_chart=bool(state.get("wants_chart", False)),
            supervisor_feedback=supervisor_feedback,
            language=lang,
            previous_turn_summary=state.get("last_turn_summary"),
        )


async def reflection_node(state: AgentState):
    """Verify no error or raw JSON leaked, capping retries strictly to prevent infinite loops."""
    with tracer.start_as_current_span("reflection_node"):
        if state.get("error"):
            return {"next_node": "END"}

        messages = state.get("messages", [])
        last_message = str(messages[-1].content) if messages else ""
        retries = int(state.get("reflection_retries") or 0)

        if "```json" in last_message or "{" in last_message or "ANALYSIS_DATA:" in last_message:
            if retries >= 1:
                sanitized = last_message.replace("{", "(").replace("}", ")").replace("```json", "").replace("```", "").strip()
                target = "designer" if state.get("wants_chart") and not state.get("visual_schema") else "END"
                return {
                    "messages": [AIMessage(content=sanitized, name="analyst")],
                    "next_node": target,
                }
            logger.warning("Reflection detected JSON leak; requesting 1 bounded rewrite.")
            return {
                "messages": [
                    SystemMessage(
                        content="SUPERVISOR OVERRIDE: Your last response contained raw JSON or braces. Rewrite as concise plain text without {} or code blocks."
                    )
                ],
                "reflection_retries": retries + 1,
                "next_node": "analyst",
            }

        if state.get("wants_chart") and not state.get("visual_schema"):
            return {"next_node": "designer"}
        return {"next_node": "END"}


async def librarian_node(state: AgentState):
    with tracer.start_as_current_span("librarian_node"):
        file_path = state.get("active_file")
        user_text = _latest_human_message(state.get("messages", []))
        lang = state.get("language") or detect_language(user_text)
        response = await librarian_agent.run(user_text, file_path, language=lang)
        return {"messages": [AIMessage(content=response, name="librarian")]}


async def general_node(state: AgentState):
    with tracer.start_as_current_span("general_node"):
        user_text = _latest_human_message(state.get("messages", []))
        lang = state.get("language") or detect_language(user_text)
        response = await general_agent.run(user_text, language=lang)
        return {"messages": [AIMessage(content=response, name="general")]}


async def designer_node(state: AgentState):
    with tracer.start_as_current_span("designer_node"):
        file_path = state.get("active_file")
        user_text = _latest_human_message(state.get("messages", []))
        lang = state.get("language") or detect_language(user_text)
        aggregated_data = state.get("raw_data_context") or []
        return await designer_agent.run(
            user_text,
            file_path,
            aggregated_data=aggregated_data,
            query_plan_dict=state.get("query_plan"),
            existing_visual_schema=state.get("visual_schema"),
            language=lang,
        )


async def reporting_node(state: AgentState):
    with tracer.start_as_current_span("reporting_node"):
        user_text = _latest_human_message(state.get("messages", []))
        lang = state.get("language") or detect_language(user_text)
        response = await reporting_agent.generate_executive_report(
            messages=state.get("messages"),
            active_file=state.get("active_file"),
            language=lang,
        )
        return {"messages": [AIMessage(content=response, name="reporting")]}


def route_decision(state: AgentState) -> Literal["analyst", "librarian", "general", "designer", "reporting"]:
    return state["next_node"]


async def init_checkpointer():
    global _checkpointer, _db_conn
    if _checkpointer is None:
        conn = await aiosqlite.connect(os.getenv("DATABASE_URL", "the_council.db"), timeout=15.0)
        await conn.execute("PRAGMA journal_mode=WAL;")
        await conn.execute("PRAGMA busy_timeout=5000;")
        await conn.execute("PRAGMA synchronous=NORMAL;")
        _db_conn = conn
        _checkpointer = AsyncSqliteSaver(conn)
        await _checkpointer.setup()
    return _checkpointer


async def close_checkpointer():
    global _checkpointer, _db_conn
    if _db_conn is not None:
        try:
            await _db_conn.close()
        except Exception as exc:
            logger.warning(f"Error closing sqlite checkpointer: {exc}")
        _db_conn = None
        _checkpointer = None


async def create_graph():
    workflow = StateGraph(AgentState)

    workflow.add_node("router", router_node)
    workflow.add_node("analyst", analyst_node)
    workflow.add_node("reflection", reflection_node)
    workflow.add_node("librarian", librarian_node)
    workflow.add_node("designer", designer_node)
    workflow.add_node("general", general_node)
    workflow.add_node("reporting", reporting_node)

    workflow.set_entry_point("router")

    workflow.add_conditional_edges(
        "router",
        route_decision,
        {
            "analyst": "analyst",
            "librarian": "librarian",
            "designer": "designer",
            "general": "general",
            "reporting": "reporting",
        },
    )

    workflow.add_edge("analyst", "reflection")

    workflow.add_conditional_edges(
        "reflection",
        lambda state: state.get("next_node", "END"),
        {
            "analyst": "analyst",
            "designer": "designer",
            "END": END,
        },
    )

    workflow.add_edge("librarian", END)
    workflow.add_edge("designer", END)
    workflow.add_edge("general", END)
    workflow.add_edge("reporting", END)

    checkpointer = await init_checkpointer()
    return workflow.compile(checkpointer=checkpointer)
