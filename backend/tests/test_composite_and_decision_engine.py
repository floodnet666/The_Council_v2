# MOCK — NÃO USAR EM PRODUÇÃO
import asyncio
from datetime import date
from typing import Any, Dict, List, Optional, Type

import polars as pl

from agents.analyst_agent import AnalystAgent
from engines.decision_engine import DecisionEngine
from engines.grammar_builder import build_composite_json_schema, build_dataset_json_schema
from engines.llm_engine import LLMTextResponse, StructuredLLMResult
from engines.polars_compiler import PolarsCompiler
from engines.stats_dossier import compute_statistical_dossier
from schemas.query_plan import (
    AggregationSpec,
    CompositeQueryPlan,
    NamedQueryStep,
    QueryPlan,
    RankComparisonSpec,
    SortSpec,
)
from utils.language_utils import build_analyst_verbalization_prompts


# MOCK — NÃO USAR EM PRODUÇÃO
class _MockTHX01Agent:
    def decide(self, state: Any, questions: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
        answers: Dict[str, Any] = {}
        state_low = str(state).lower()
        for qid, qdef in questions.items():
            qtype = qdef.get("type")
            if qtype == "choice":
                opts = list((qdef.get("criteria") or qdef.get("options") or {}).keys())
                probs = {opt: (0.78 if opt == "analyst" else 0.05) for opt in opts}
                answers[qid] = {"type": "choice", "choice": "analyst", "probabilities": probs}
            elif qtype == "noul":
                if qid in ("date", "item_description", "bottles_sold", "sale_dollars", "city"):
                    answers[qid] = {"type": "noul", "noul": 0.92}
                elif qid == "is_compound":
                    p = 0.91 if ("correspondem" in state_low or ("?" in state_low and state_low.count("?") >= 2)) else 0.12
                    answers[qid] = {"type": "noul", "noul": p}
                elif qid == "needs_thinking":
                    p = 0.85 if ("correspondem" in state_low or "diferença" in state_low) else 0.15
                    answers[qid] = {"type": "noul", "noul": p}
                elif qid == "inherits_scope":
                    p = 0.88 if ("desses" in state_low or "mesmo período" in state_low) else 0.18
                    answers[qid] = {"type": "noul", "noul": p}
                elif qid == "aligned":
                    answers[qid] = {"type": "noul", "noul": 0.86}
                else:
                    answers[qid] = {"type": "noul", "noul": 0.08}
        return {"model": "MOCK-THX-01", "answers": answers}


# MOCK — NÃO USAR EM PRODUÇÃO
class _ScriptedLLM:
    def __init__(self, results: List[StructuredLLMResult], text_reply: str = "Resposta mock"):
        self._results = list(results)
        self._text_reply = text_reply
        self.calls: List[Dict[str, Any]] = []

    async def generate_structured(
        self,
        prompt: str,
        schema_cls: Type[Any],
        system_prompt: Optional[str] = None,
        json_schema: Optional[Dict[str, Any]] = None,
        grammar: Optional[str] = None,
        enable_thinking: Optional[bool] = None,
        temperature: float = 0.0,
        max_tokens: int = 1536,
    ) -> StructuredLLMResult:
        self.calls.append({"prompt": prompt, "enable_thinking": enable_thinking, "schema_cls": schema_cls.__name__})
        if self._results:
            return self._results.pop(0)
        return StructuredLLMResult(parsed=None, raw_text="", error="empty_mock", elapsed_s=0.01)

    async def ainvoke(self, prompt: str, **kwargs) -> LLMTextResponse:
        return LLMTextResponse(content=self._text_reply, elapsed_s=0.01)


def _sample_liquor_ldf() -> pl.LazyFrame:
    return pl.DataFrame(
        {
            "date": [
                date(2019, 5, 1),
                date(2020, 6, 1),
                date(2020, 7, 1),
                date(2020, 8, 1),
                date(2020, 9, 1),
                date(2020, 9, 15),
            ],
            "item_description": [
                "Jack Daniels Old #7 Black Lbl",
                "Fireball Cinnamon Whiskey",
                "Titos Handmade Vodka",
                "Black Velvet",
                "Hawkeye Vodka",
                "Fireball Cinnamon Whiskey",
            ],
            "city": [
                "DES MOINES",
                "Des Moines",
                "Des Moines",
                "Cedar Rapids",
                "DES MOINES",
                "Cedar Rapids",
            ],
            "bottles_sold": [100, 300, 200, 150, 180, 250],
            "sale_dollars": [5000.0, 900.0, 4000.0, 1800.0, 1200.0, 750.0],
        }
    ).lazy()


def test_composite_query_plan_and_case_normalized_city():
    ldf = _sample_liquor_ldf()
    partition = {
        "all_cols": ["date", "item_description", "city", "bottles_sold", "sale_dollars"],
        "numeric_cols": ["bottles_sold", "sale_dollars"],
        "date_cols": ["date"],
        "categorical_cols": ["item_description", "city"],
        "boolean_cols": [],
        "id_cols": [],
    }
    compiler = PolarsCompiler(ldf, partition, {"semantic_types": {}})

    composite = CompositeQueryPlan(
        steps=[
            NamedQueryStep(
                step_id="top5_qty",
                purpose="Top products by bottles sold",
                plan=QueryPlan(
                    group_by=["item_description"],
                    aggregations=[AggregationSpec(op="sum", column="bottles_sold", alias="total_bottles")],
                    sort_by=[SortSpec(column="total_bottles", descending=True)],
                    limit=3,
                ),
            ),
            NamedQueryStep(
                step_id="top5_rev",
                purpose="Top products by sales dollars",
                plan=QueryPlan(
                    group_by=["item_description"],
                    aggregations=[AggregationSpec(op="sum", column="sale_dollars", alias="total_sales")],
                    sort_by=[SortSpec(column="total_sales", descending=True)],
                    limit=3,
                ),
            ),
            NamedQueryStep(
                step_id="best_city",
                purpose="Best city by total revenue (case-normalized)",
                plan=QueryPlan(
                    group_by=["city"],
                    aggregations=[AggregationSpec(op="sum", column="sale_dollars", alias="total_sales")],
                    sort_by=[SortSpec(column="total_sales", descending=True)],
                    limit=1,
                    normalize_case=True,
                ),
            ),
        ],
        comparisons=[
            RankComparisonSpec(left_step="top5_qty", right_step="top5_rev", key_column="item_description")
        ],
    )

    res = compiler.execute_composite(composite)
    assert res["error"] is None
    # Best city consolidates 'DES MOINES' (5000+1200) + 'Des Moines' (900+4000) = 11100.0
    city_rows = res["step_results"]["best_city"]["data"]
    assert len(city_rows) == 1
    assert city_rows[0]["city"].upper() == "DES MOINES"
    assert abs(city_rows[0]["total_sales"] - 11100.0) < 1e-6

    comp = res["comparisons"][0]
    assert comp["exact_set_match"] is False
    assert comp["exact_order_match"] is False
    assert "Titos Handmade Vodka" in comp["overlap_items"]
    assert "Jack Daniels Old #7 Black Lbl" in comp["only_in_right"]

    # Combined frontend rows preserve 'consulta' tag
    assert any(r.get("consulta") == "best_city" for r in res["data"])

    # Invalid step reference caught
    bad_comp = CompositeQueryPlan(
        steps=composite.steps,
        comparisons=[RankComparisonSpec(left_step="top5_qty", right_step="missing_step", key_column="item_description")],
    )
    bad_res = compiler.execute_composite(bad_comp)
    assert bad_res["error"] is not None


def test_composite_json_schema_structure():
    partition = {
        "all_cols": ["date", "item_description", "city", "bottles_sold", "sale_dollars"],
        "numeric_cols": ["bottles_sold", "sale_dollars"],
        "date_cols": ["date"],
        "categorical_cols": ["item_description", "city"],
        "boolean_cols": [],
        "id_cols": [],
    }
    c_schema = build_composite_json_schema(partition)
    assert "steps" in c_schema["properties"]
    assert c_schema["properties"]["steps"]["minItems"] == 1
    assert c_schema["properties"]["steps"]["maxItems"] == 4
    assert "comparisons" in c_schema["properties"]
    s_schema = build_dataset_json_schema(partition)
    assert "normalize_case" not in s_schema["properties"]
    assert QueryPlan().normalize_case is True


def test_decision_engine_schema_pruning_classification_and_routing():
    all_cols = [
        "invoice_item_number", "date", "store_number", "store_name", "address", "city",
        "zip_code", "store_location", "county_number", "county", "category", "category_name",
        "vendor_number", "vendor_name", "item_number", "item_description", "pack",
        "bottle_volume_ml", "state_bottle_cost", "state_bottle_retail", "bottles_sold",
        "sale_dollars", "volume_sold_liters", "volume_sold_gallons", "ano", "mes_ano", "dia_semana_idx",
    ]
    catalog = "rows=19666763\n" + "\n".join(f"{c}: Str(10)" for c in all_cols)
    partition = {
        "all_cols": all_cols,
        "numeric_cols": ["pack", "bottle_volume_ml", "state_bottle_cost", "state_bottle_retail", "bottles_sold", "sale_dollars", "volume_sold_liters", "volume_sold_gallons", "ano", "dia_semana_idx"],
        "date_cols": ["date"],
        "categorical_cols": ["invoice_item_number", "store_number", "store_name", "address", "city", "zip_code", "store_location", "county_number", "county", "category", "category_name", "vendor_number", "vendor_name", "item_number", "item_description", "mes_ano"],
        "boolean_cols": [],
        "id_cols": ["invoice_item_number", "store_number", "vendor_number", "item_number"],
        "low_card_values": {},
    }

    de_mock = DecisionEngine(agent=_MockTHX01Agent(), enabled=True)
    # Q1: Top 3 products last semester by quantity
    q1_cat, q1_part, _ = de_mock.select_relevant_columns(
        "top3 produto no ultimo semestre por quantidade de vendas",
        catalog,
        partition,
        min_cols=5,
        max_cols=10,
    )
    for must_q1 in ("date", "item_description", "bottles_sold"):
        assert must_q1 in q1_part["all_cols"]
    assert "[quantity/units sold]" in q1_cat

    # Q2: Compound Top-5 qty vs Top-5 rev + best city
    pruned_cat, pruned_part, scores = de_mock.select_relevant_columns(
        "O top 5 produtos mais vendidos correspondem aos top5 com maior valor de vendas( faturado) ? Qual a melhor cidade por faturamento?",
        catalog,
        partition,
        min_cols=5,
        max_cols=10,
    )
    assert 5 <= len(pruned_part["all_cols"]) <= 10
    for must_have in ("item_description", "bottles_sold", "sale_dollars", "city"):
        assert must_have in pruned_part["all_cols"]
    assert "zip_code" not in pruned_part["all_cols"]
    assert "store_location" not in pruned_part["all_cols"]
    assert pruned_cat.startswith("rows=19666763")
    assert "[total revenue/sales value]" in pruned_cat
    assert len(scores) > 0

    # Q2-EN: Best-selling vs revenue + best city (regression: must keep bottles_sold & sale_dollars)
    en_cat, en_part, _ = de_mock.select_relevant_columns(
        "Do the top 5 best-selling products match the top 5 by highest sales value (revenue)? Which is the best city by revenue?",
        catalog,
        partition,
        min_cols=5,
        max_cols=10,
    )
    for must_en in ("item_description", "bottles_sold", "sale_dollars", "city"):
        assert must_en in en_part["all_cols"]
    assert "zip_code" not in en_part["all_cols"]

    cls_compound = de_mock.classify_query(
        "O top 5 produtos mais vendidos correspondem aos top5 com maior valor de vendas( faturado) ? Qual a melhor cidade por faturamento?"
    )
    assert cls_compound["is_compound"] is True
    assert cls_compound["needs_thinking"] is True

    cls_followup = de_mock.classify_query(
        "Desses produtos no mesmo período, qual teve maior lucro?",
        previous_context="Top 3 in last_n_months=6",
    )
    assert cls_followup["inherits_previous_scope"] is True

    assert de_mock.route_intent("o que está derrubando nossa margem?") == "analyst"

    # Disabled fallback keeps schema completely unchanged
    de_off = DecisionEngine(enabled=False)
    same_cat, same_part, _ = de_off.select_relevant_columns("top 3", catalog, partition)
    assert same_cat == catalog
    assert same_part["all_cols"] == all_cols


def test_stats_dossier_truncation_and_verbalization_cleanup():
    df_3 = pl.DataFrame(
        {
            "item_description": ["A", "B", "C"],
            "total_bottles": [100, 60, 40],
        }
    )
    dossier_trunc = compute_statistical_dossier(df_3, QueryPlan(limit=3))
    assert dossier_trunc["truncated_by_limit"] is True
    assert "scope_note" in dossier_trunc
    assert "top1_share_pct" not in dossier_trunc["metrics"]["total_bottles"]
    assert "top3_share_pct" not in dossier_trunc["metrics"]["total_bottles"]

    dossier_full = compute_statistical_dossier(df_3, QueryPlan(limit=None))
    assert dossier_full["truncated_by_limit"] is False
    assert dossier_full["metrics"]["total_bottles"]["top1_share_pct"] == 50.0

    sys_no_corr, _ = build_analyst_verbalization_prompts(
        "pt", "top 3", "[]", 3, 3, "{}", has_correlation=False, is_composite=False
    )
    assert "spurious_risk" not in sys_no_corr

    sys_corr, _ = build_analyst_verbalization_prompts(
        "pt", "correlacao", "[]", 3, 3, "{}", has_correlation=True, is_composite=True
    )
    assert "spurious_risk" in sys_corr


def test_analyst_fail_fast_connection_and_timeout_fallback(tmp_path):
    csv_path = tmp_path / "mini.csv"
    _sample_liquor_ldf().collect().write_csv(csv_path)
    from engines.data_engine import DataEngine

    # 1. Connection error fails fast after 1 call (no wasted retry)
    de = DataEngine()
    conn_llm = _ScriptedLLM(
        [StructuredLLMResult(parsed=None, error="CONNECTION_ERROR: All connection attempts failed")]
    )
    agent_conn = AnalystAgent(data_engine=de, llm_client=conn_llm, decision_engine=DecisionEngine(enabled=False))
    res_conn = asyncio.run(agent_conn.plan_and_execute("total sales", str(csv_path)))
    assert res_conn["error"] is not None
    assert len(conn_llm.calls) == 1

    # 2. Timeout with enable_thinking=True falls back immediately to enable_thinking=False
    good_plan = QueryPlan(aggregations=[AggregationSpec(op="sum", column="sale_dollars", alias="total_sales")])
    timeout_llm = _ScriptedLLM(
        [
            StructuredLLMResult(parsed=None, error="TIMEOUT: ReadTimeout"),
            StructuredLLMResult(parsed=good_plan, error=None),
        ]
    )
    agent_to = AnalystAgent(data_engine=de, llm_client=timeout_llm, decision_engine=DecisionEngine(enabled=False))
    res_to = asyncio.run(agent_to.plan_and_execute("total sales", str(csv_path), enable_thinking=True))
    assert res_to["error"] is None
    assert len(timeout_llm.calls) == 2
    assert timeout_llm.calls[0]["enable_thinking"] is True
    assert timeout_llm.calls[1]["enable_thinking"] is False
