# MOCK — NÃO USAR EM PRODUÇÃO
import json
import os
import pytest
import httpx
from langchain_core.messages import HumanMessage, AIMessage, SystemMessage

from engines.data_engine import DataEngine

VENDAS_PATH = os.path.join(os.path.dirname(__file__), "../uploads/vendas_complexas_100k.csv")


def _make_mock_transport_factory(responses_queue):
    """Build a deterministic httpx.MockTransport returning queued OpenAI-style responses."""
    captured_requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        body = json.loads(request.content.decode("utf-8"))
        captured_requests.append(body)
        if not responses_queue:
            return httpx.Response(500, json={"error": "No more mock responses"})
        next_resp = responses_queue.pop(0)
        if isinstance(next_resp, Exception):
            raise next_resp
        status_code, payload = next_resp
        return httpx.Response(status_code, json=payload)

    return httpx.MockTransport(handler), captured_requests


async def test_llama_cpp_client_structured_json_think_strip_and_errors():
    from engines.llm_engine import LlamaCppClient
    from schemas.query_plan import QueryPlan

    plan_json = json.dumps({
        "derived_columns": [],
        "filters": [],
        "group_by": ["status_pedido"],
        "aggregations": [{"op": "count", "column": "*", "alias": "total"}],
        "having": [],
        "select_columns": [],
        "distinct": False,
        "sort_by": [],
        "limit": 10,
        "chart_override": None,
    })
    queue = [
        (200, {"choices": [{"message": {"content": f"<think>reasoning here</think>\n{plan_json}"}}], "timings": {"predicted_per_second": 42.5}}),
        (500, {"error": "server failure"}),
        (200, {"choices": [{"message": {"content": "not valid json"}}]}),
    ]
    transport, captured = _make_mock_transport_factory(queue)
    client = LlamaCppClient(base_url="http://127.0.0.1:8089", model="test-model", transport=transport)

    assert await client.health_check() is True

    res = await client.generate_structured(
        prompt="Count rows by status_pedido",
        schema_cls=QueryPlan,
        json_schema={"type": "object"},
        grammar="root ::= \"{}\"",
        enable_thinking=False,
    )
    assert res.error is None
    assert res.parsed is not None
    assert res.parsed.group_by == ["status_pedido"]
    assert res.reasoning == "reasoning here"
    assert res.decode_tps == 42.5
    assert captured[0]["temperature"] == 0.0
    assert captured[0]["chat_template_kwargs"] == {"enable_thinking": False}
    assert "grammar" in captured[0]

    # HTTP 500 handled gracefully without crash
    res_err = await client.generate_structured(prompt="x", schema_cls=QueryPlan)
    assert res_err.parsed is None
    assert res_err.error is not None

    # Malformed JSON handled gracefully
    res_bad = await client.generate_structured(prompt="x", schema_cls=QueryPlan)
    assert res_bad.parsed is None
    assert res_bad.error is not None


async def test_router_agent_word_boundaries_and_english_charts():
    from agents.router_agent import RouterAgent

    router = RouterAgent()
    assert await router.route("Generate an executive report", {}) == "reporting"
    assert await router.route("How to import Polars?", {}) == "librarian"
    assert await router.route("Create a bar chart of total sales", {}) == "designer"
    assert await router.route("Qual o total de vendas por status?", {}) == "analyst"
    assert await router.route("Olá, tudo bem?", {}) == "general"


async def test_analyst_agent_uses_ir_visual_data_and_records_artifact():
    from engines.llm_engine import LlamaCppClient
    from agents.analyst_agent import AnalystAgent
    from engines.artifact_store import artifact_store

    # First LLM response: wrong filter typo -> triggers Stage B predicate relaxation!
    bad_plan = json.dumps({
        "derived_columns": [],
        "filters": [{"column": "status_pedido", "op": "eq", "value": "Delivred"}],
        "group_by": ["status_pedido"],
        "aggregations": [{"op": "sum", "column": "valor_bruto", "alias": "total_bruto"}],
        "having": [],
        "select_columns": [],
        "distinct": False,
        "sort_by": [],
        "limit": 10,
        "chart_override": None,
    })
    # Repair LLM response: fixed value "Delivered"
    good_plan = json.dumps({
        "derived_columns": [],
        "filters": [{"column": "status_pedido", "op": "eq", "value": "Delivered"}],
        "group_by": ["status_pedido"],
        "aggregations": [{"op": "sum", "column": "valor_bruto", "alias": "total_bruto"}],
        "having": [],
        "select_columns": [],
        "distinct": False,
        "sort_by": [],
        "limit": 10,
        "chart_override": None,
    })
    verbal_reply = "Os pedidos Delivered somaram o total exato apurado no Polars."

    queue = [
        (200, {"choices": [{"message": {"content": bad_plan}}]}),
        (200, {"choices": [{"message": {"content": good_plan}}]}),
        (200, {"choices": [{"message": {"content": verbal_reply}}]}),
    ]
    transport, captured = _make_mock_transport_factory(queue)
    mock_llm = LlamaCppClient(base_url="http://127.0.0.1:8089", model="test", transport=transport)

    eng = DataEngine()
    agent = AnalystAgent(eng, llm_client=mock_llm)
    out = await agent.run("Qual a soma de valor_bruto para pedidos Delivered?", VENDAS_PATH, wants_chart=True)

    assert not out.get("error")
    assert out["raw_data_context"]
    assert out["raw_data_context"][0]["status_pedido"] == "Delivered"
    assert out["visual_schema"] is not None
    assert out["visual_schema"]["x_axis"] == "status_pedido"
    assert out["visual_schema"]["y_axis"] == "total_bruto"

    # Repair prompt MUST preserve original question and include predicate-relaxation suggestions
    repair_prompt = captured[1]["messages"][-1]["content"]
    assert "Delivered" in repair_prompt
    assert "Qual a soma de valor_bruto para pedidos Delivered?" in repair_prompt

    # Summary prompt MUST include visual_data rows (not hidden!)
    summary_prompt = captured[2]["messages"][-1]["content"]
    assert "Delivered" in summary_prompt
    assert "total_bruto" in summary_prompt

    # ArtifactStore MUST have recorded the result for ReportingAgent
    snap = artifact_store.snapshot()
    assert len(snap["results"]) >= 1


def test_manage_messages_only_pins_system_message():
    from workflow.state import manage_messages

    # When index 0 is HumanMessage (not SystemMessage), do NOT pin Turn 1 HumanMessage forever
    msgs = [HumanMessage(content=f"msg_{i}") for i in range(25)]
    trimmed = manage_messages([], msgs)
    assert len(trimmed) == 20
    assert trimmed[0].content == "msg_5"

    # When index 0 IS SystemMessage, preserve it
    sys_msgs = [SystemMessage(content="sys")] + [HumanMessage(content=f"msg_{i}") for i in range(24)]
    trimmed_sys = manage_messages([], sys_msgs)
    assert len(trimmed_sys) == 20
    assert trimmed_sys[0].content == "sys"
    assert trimmed_sys[1].content == "msg_5"
