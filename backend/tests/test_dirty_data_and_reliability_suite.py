# MOCK — NÃO USAR EM PRODUÇÃO
import asyncio
from typing import Any, List

import polars as pl
import pytest

from agents.analyst_agent import AnalystAgent
from engines.data_engine import DataEngine
from engines.decision_engine import DecisionEngine
from engines.grammar_builder import build_composite_json_schema, build_dataset_json_schema
from engines.llm_engine import LLMTextResponse, StructuredLLMResult
from engines.polars_compiler import PolarsCompiler
from schemas.query_plan import (
    AggregationSpec,
    CompositeQueryPlan,
    FilterSpec,
    NamedQueryStep,
    QueryPlan,
    SortSpec,
    StepFilterSpec,
)
from utils.benchmark_evaluators import compute_pass_k, verify_grounded_response

DIRTY_CSV = r"e:\The_Council_v2\backend\tests\datasets\dirty_sales_trap.csv"


# MOCK — NÃO USAR EM PRODUÇÃO
class _MockSingleLLM:
    def __init__(self, parsed_obj: Any):
        self._obj = parsed_obj
        self.ainvoke_calls: List[str] = []

    async def generate_structured(self, **kwargs) -> StructuredLLMResult:
        return StructuredLLMResult(parsed=self._obj, raw_text="{}", elapsed_s=0.01)

    async def ainvoke(self, prompt: str, **kwargs) -> LLMTextResponse:
        self.ainvoke_calls.append(prompt)
        return LLMTextResponse(content="Abstenção mock.", elapsed_s=0.01)


def test_dirty_data_ingestion_nulls_mixed_dates_and_invalid_numbers():
    de = DataEngine()
    assert de.load_data(DIRTY_CSV)
    df = de.df.collect()

    assert df.schema["date"] == pl.Date
    assert df.schema["revenue"] == pl.Float64
    assert df.schema["quantity"] in (pl.Int64, pl.Int32, pl.Float64)

    # Mixed formats: '2020-05-10' AND '05/15/2020' both parsed; 'not_a_date' and '' became null
    assert df["date"].null_count() == 2
    assert df["city"].null_count() == 3  # 'N/A', '   ', '#N/A'
    assert df["product"].null_count() == 3  # 'NULL', '-', 'None'
    assert df["revenue"].null_count() == 2  # 'N/A', 'erro'
    assert df["quantity"].null_count() == 2  # 'erro', 'None'


def test_canonical_text_consolidation_accents_whitespace_and_filters():
    de = DataEngine()
    assert de.load_data(DIRTY_CSV)
    compiler = PolarsCompiler(de.df, de.get_schema_partition(), de.metadata)

    # Group by city consolidating '  São   Paulo  ' + 'SAO PAULO' + 'são paulo' and Des Moines variants
    city_plan = QueryPlan(
        filters=[FilterSpec(column="city", op="is_not_null")],
        group_by=["city"],
        aggregations=[AggregationSpec(op="sum", column="revenue", alias="total_revenue")],
        sort_by=[SortSpec(column="total_revenue", descending=True)],
        normalize_case=True,
    )
    res = compiler.execute(city_plan)
    assert res["error"] is None
    assert len(res["data"]) == 2
    assert res["data"][0]["total_revenue"] == pytest.approx(2450.0, abs=1e-2)
    assert res["data"][1]["total_revenue"] == pytest.approx(2100.5, abs=1e-2)

    # Accent/case/whitespace-insensitive filter match: 'sao paulo' matches all 3 São Paulo rows
    filter_plan = QueryPlan(
        filters=[FilterSpec(column="city", op="eq", value="sao paulo")],
        aggregations=[AggregationSpec(op="sum", column="revenue", alias="sp_rev")],
    )
    fres = compiler.execute(filter_plan)
    assert fres["error"] is None
    assert fres["data"][0]["sp_rev"] == pytest.approx(2100.5, abs=1e-2)


def test_dependent_multistep_chaining_via_step_filters():
    de = DataEngine()
    assert de.load_data(DIRTY_CSV)
    compiler = PolarsCompiler(de.df, de.get_schema_partition(), de.metadata)

    comp = CompositeQueryPlan(
        steps=[
            NamedQueryStep(
                step_id="top2_products",
                purpose="Top 2 products by total quantity",
                plan=QueryPlan(
                    filters=[FilterSpec(column="product", op="is_not_null")],
                    group_by=["product"],
                    aggregations=[AggregationSpec(op="sum", column="quantity", alias="total_qty")],
                    sort_by=[SortSpec(column="total_qty", descending=True)],
                    limit=2,
                    normalize_case=True,
                ),
            ),
            NamedQueryStep(
                step_id="cities_for_top2",
                purpose="City revenue restricted to top 2 products",
                step_filters=[
                    StepFilterSpec(column="product", source_step="top2_products", source_column="product")
                ],
                plan=QueryPlan(
                    filters=[FilterSpec(column="city", op="is_not_null")],
                    group_by=["city"],
                    aggregations=[AggregationSpec(op="sum", column="revenue", alias="top2_rev")],
                    sort_by=[SortSpec(column="top2_rev", descending=True)],
                    normalize_case=True,
                ),
            ),
        ],
    )
    res = compiler.execute_composite(comp)
    assert res["error"] is None
    top2 = res["step_results"]["top2_products"]["data"]
    assert len(top2) == 2
    assert top2[0]["total_qty"] == 28
    assert top2[1]["total_qty"] == 27

    cities = res["step_results"]["cities_for_top2"]["data"]
    assert len(cities) == 2
    # Excludes Gin Seco (-50.00), so Des Moines revenue for top2 is 2500.00 (not 2450.00)
    assert cities[0]["top2_rev"] == pytest.approx(2500.0, abs=1e-2)
    assert cities[1]["top2_rev"] == pytest.approx(2100.5, abs=1e-2)

    # Invalid forward/missing step reference fails Stage A cleanly
    bad_comp = CompositeQueryPlan(
        steps=[
            NamedQueryStep(
                step_id="only_step",
                step_filters=[StepFilterSpec(column="product", source_step="nonexistent", source_column="product")],
                plan=QueryPlan(aggregations=[AggregationSpec(op="count", column="*", alias="n")]),
            )
        ]
    )
    assert compiler.execute_composite(bad_comp)["error"] is not None


def test_abstention_unanswerable_reason_and_schema_fields():
    partition = {
        "all_cols": ["date", "city", "product", "quantity", "revenue"],
        "numeric_cols": ["quantity", "revenue"],
        "date_cols": ["date"],
        "categorical_cols": ["city", "product"],
        "boolean_cols": [],
        "id_cols": [],
    }
    ds_schema = build_dataset_json_schema(partition)
    cs_schema = build_composite_json_schema(partition)
    assert "unanswerable_reason" in ds_schema["properties"]
    assert "unanswerable_reason" in cs_schema["properties"]
    assert "step_filters" in cs_schema["properties"]["steps"]["items"]["properties"]

    de = DataEngine()
    llm = _MockSingleLLM(QueryPlan(unanswerable_reason="Coluna 'icms_tax' não existe neste dataset."))
    agent = AnalystAgent(data_engine=de, llm_client=llm, decision_engine=DecisionEngine(enabled=False))

    out = asyncio.run(agent.run("Qual o imposto ICMS médio?", DIRTY_CSV, language="pt"))
    assert out["error"] is None
    assert "icms_tax" in out["messages"][0].content.lower() or "não" in out["messages"][0].content.lower()
    assert len(llm.ainvoke_calls) == 0


def test_benchmark_evaluators_grounding_negation_and_pass_k():
    vd = [{"item_description": "Fireball Cinnamon Whiskey", "total_bottles": 1373346}]
    dossier = {"truncated_by_limit": True, "metrics": {"total_bottles": {"sum": 1373346}}}

    ok = verify_grounded_response(
        "1. Fireball Cinnamon Whiskey — 1.373.346 garrafas. Como a consulta foi truncada, esses itens não representam 100% do dataset.",
        vd,
        dossier,
        truncated_by_limit=True,
    )
    assert ok["grounded"] is True
    assert ok["unnegated_100pct_fallacy"] is False
    assert ok["spurious_risk_leak"] is False

    bad_num = verify_grounded_response(
        "Fireball vendeu 9.999.999 garrafas no total.",
        vd,
        dossier,
        truncated_by_limit=True,
    )
    assert bad_num["grounded"] is False
    assert 9999999.0 in bad_num["ungrounded_numbers"]

    bad_100 = verify_grounded_response(
        "Esses itens representam 100% do volume total do período.",
        vd,
        dossier,
        truncated_by_limit=True,
    )
    assert bad_100["unnegated_100pct_fallacy"] is True

    bad_spurious = verify_grounded_response(
        "Não há spurious_risk neste ranking.",
        vd,
        dossier,
        truncated_by_limit=True,
    )
    assert bad_spurious["spurious_risk_leak"] is True

    assert compute_pass_k([True, True, True]) == {"k": 3, "pass_at_1": True, "pass_pow_k": True, "pass_count": 3, "pass_rate": 1.0}
    assert compute_pass_k([True, False, True]) == {"k": 3, "pass_at_1": True, "pass_pow_k": False, "pass_count": 2, "pass_rate": 0.6667}

    # Verify mean and range (max - min) over visual_data are treated as grounded
    vd_range = [
        {"item_description": "A", "total_bottles": 1373346},
        {"item_description": "B", "total_bottles": 674857},
        {"item_description": "C", "total_bottles": 657794},
    ]
    range_ok = verify_grounded_response(
        "Média di 901.999 e scarto tra primo e terzo di 715.552 bottiglie.",
        vd_range,
        {"truncated_by_limit": True},
    )
    assert range_ok["grounded"] is True
    assert range_ok["ungrounded_numbers"] == []


def test_typo_tolerant_schema_linking_and_dependent_compound_cues():
    de = DecisionEngine(enabled=True)
    de._init_attempted = True  # Keep offline unit test independent of local THX-01 weights
    all_cols = [
        "invoice_and_item_number", "date", "store_number", "store_name", "address",
        "city", "zip_code", "store_location", "county_number", "county",
        "category", "category_name", "vendor_number", "vendor_name",
        "item_number", "item_description", "pack", "bottle_volume_ml",
        "state_bottle_cost", "state_bottle_retail", "bottles_sold",
        "sale_dollars", "volume_sold_liters", "volume_sold_gallons",
    ]
    catalog = "rows=5000\n" + "\n".join(f"{c}: text" for c in all_cols)
    partition = {
        "all_cols": all_cols,
        "numeric_cols": ["bottle_volume_ml", "bottles_sold", "sale_dollars", "volume_sold_liters"],
        "date_cols": ["date"],
        "categorical_cols": ["store_name", "city", "county", "category_name", "vendor_name", "item_description"],
        "boolean_cols": [],
        "id_cols": ["invoice_and_item_number", "store_number", "item_number"],
        "low_card_values": {},
        "row_count": 5000,
    }
    _, pruned, _ = de.select_relevant_columns(
        "top3 prodto no ultmo semstre por quantidde de vend",
        catalog,
        partition,
        max_cols=10,
    )
    kept = set(pruned["all_cols"])
    assert "date" in kept
    assert "item_description" in kept
    assert "bottles_sold" in kept

    cls_res = de.classify_query("Para os top 2 produtos por quantidade, qual a melhor cidade por receita?")
    assert cls_res["is_compound"] is True
