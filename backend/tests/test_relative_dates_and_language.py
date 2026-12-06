# MOCK — NÃO USAR EM PRODUÇÃO
import asyncio
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional, Type

import polars as pl
import pytest

from agents.analyst_agent import AnalystAgent
from engines.data_engine import DataEngine
from engines.grammar_builder import build_dataset_gbnf, build_dataset_json_schema
from engines.llm_engine import LLMTextResponse, StructuredLLMResult
from engines.polars_compiler import PolarsCompiler
from schemas.query_plan import AggregationSpec, FilterSpec, QueryPlan, SortSpec
from utils.language_utils import (
    build_analyst_verbalization_prompts,
    detect_language,
    format_chart_description,
    get_localized_text,
)


# MOCK — NÃO USAR EM PRODUÇÃO
class _ScriptedFakeLLM:
    def __init__(self, plans: List[QueryPlan], text_reply: str = "Ok"):
        self._plans = list(plans)
        self._text_reply = text_reply
        self.calls: List[str] = []

    async def generate_structured(
        self,
        prompt: str,
        schema_cls: Type[QueryPlan],
        system_prompt: Optional[str] = None,
        json_schema: Optional[Dict[str, Any]] = None,
        grammar: Optional[str] = None,
        enable_thinking: Optional[bool] = None,
        temperature: float = 0.0,
        max_tokens: int = 1536,
    ) -> StructuredLLMResult:
        self.calls.append(prompt)
        plan = self._plans.pop(0) if self._plans else None
        return StructuredLLMResult(
            parsed=plan,
            raw_text=plan.model_dump_json() if plan else "",
            elapsed_s=0.01,
            decode_tps=100.0,
        )

    async def ainvoke(self, prompt: str, **kwargs) -> LLMTextResponse:
        return LLMTextResponse(content=self._text_reply, elapsed_s=0.01, decode_tps=100.0)


@pytest.mark.parametrize(
    "text,expected",
    [
        ("top3 produto no ultimo semestre por quantidade de vendas", "pt"),
        ("top3 bottles_sold no ultimo semestre", "pt"),
        ("quali sono i top 3 prodotti nell'ultimo semestre per quantità di vendite?", "it"),
        ("top 3 bottles_sold per città nell'ultimo semestre", "it"),
        ("vendite per prodotto", "it"),
        ("top 3 products in the last semester by bottles_sold", "en"),
        ("cuáles son los 3 productos más vendidos en el último semestre?", "es"),
        ("quels sont les 3 produits les plus vendus au dernier semestre?", "fr"),
        ("was sind die top 3 produkte im letzten halbjahr nach verkaufsmenge?", "de"),
    ],
)
def test_detect_language_multilingual_with_snake_case_cols(text: str, expected: str):
    assert detect_language(text) == expected


def test_verbalization_prompts_and_chart_descriptions_localized():
    sys_it, user_it = build_analyst_verbalization_prompts(
        language="it",
        user_question="quali sono i top 3 prodotti nell'ultimo semestre per quantità di vendite?",
        preview_rows_json='[{"item_description": "Fireball Cinnamon Whiskey", "total_bottles": 1373346}]',
        preview_count=1,
        total_count=1,
        dossier_json="{}",
    )
    assert "italiano" in sys_it.lower()
    assert "esclusivamente" in sys_it.lower() or "obbligatoriamente" in sys_it.lower()
    assert "inglese" in sys_it.lower()
    assert "domanda" in user_it.lower()

    sys_pt, user_pt = build_analyst_verbalization_prompts(
        language="pt",
        user_question="top3 produto no ultimo semestre por quantidade de vendas",
        preview_rows_json='[{"item_description": "Fireball Cinnamon Whiskey", "total_bottles": 1373346}]',
        preview_count=1,
        total_count=1,
        dossier_json="{}",
    )
    assert "português" in sys_pt.lower()
    assert "exclusivamente" in sys_pt.lower()
    assert "pergunta" in user_pt.lower()

    desc_it = format_chart_description("it", "bar", "bottles_sold", "item_description")
    assert "grafico" in desc_it.lower()
    assert "gráfico" not in desc_it.lower()
    assert "che mostra" in desc_it.lower()

    assert get_localized_text("it", "no_active_file_analyst") != get_localized_text("pt", "no_active_file_analyst")


def test_grammar_and_json_schema_include_relative_date_ops():
    partition = {
        "all_cols": ["date", "item_description", "bottles_sold"],
        "numeric_cols": ["bottles_sold"],
        "date_cols": ["date"],
        "categorical_cols": ["item_description"],
        "boolean_cols": [],
        "id_cols": [],
    }
    schema = build_dataset_json_schema(partition)
    op_enum = schema["properties"]["filters"]["items"]["properties"]["op"]["enum"]
    assert "last_n_months" in op_enum
    assert "last_n_days" in op_enum

    gbnf = build_dataset_gbnf(partition)
    assert '\\"last_n_months\\"' in gbnf
    assert '\\"last_n_days\\"' in gbnf


def test_polars_compiler_validates_and_executes_relative_dates():
    df_date = pl.DataFrame(
        {
            "date": [
                date(2019, 1, 10),
                date(2020, 3, 29),  # outside last 6mo from 2020-09-30 (cutoff 2020-03-30)
                date(2020, 3, 30),  # included
                date(2020, 6, 15),  # included
                date(2020, 9, 10),  # inside last 30 days (cutoff 2020-08-31)
                date(2020, 9, 30),  # max date
            ],
            "item_description": ["Prod A", "Prod D", "Prod B", "Prod A", "Prod C", "Prod A"],
            "bottles_sold": [1000, 900, 50, 200, 120, 80],
        }
    )
    partition = {
        "all_cols": ["date", "item_description", "bottles_sold"],
        "numeric_cols": ["bottles_sold"],
        "date_cols": ["date"],
        "categorical_cols": ["item_description"],
        "boolean_cols": [],
        "id_cols": [],
    }
    compiler = PolarsCompiler(df_date.lazy(), partition, {"semantic_types": {}})

    # Invalid cases rejected
    assert compiler.validate_plan(
        QueryPlan(filters=[FilterSpec(column="item_description", op="last_n_months", value=6)])
    ) is not None
    assert compiler.validate_plan(
        QueryPlan(filters=[FilterSpec(column="date", op="last_n_months", value=0)])
    ) is not None
    assert compiler.validate_plan(
        QueryPlan(filters=[FilterSpec(column="date", op="last_n_months", value=None)])
    ) is not None
    assert compiler.validate_plan(
        QueryPlan(filters=[FilterSpec(column="date", op="last_n_months", value=True)])
    ) is not None

    # Valid last_n_months=6 Top 3
    plan_6mo = QueryPlan(
        filters=[FilterSpec(column="date", op="last_n_months", value=6)],
        group_by=["item_description"],
        aggregations=[AggregationSpec(op="sum", column="bottles_sold", alias="total_bottles")],
        sort_by=[SortSpec(column="total_bottles", descending=True)],
        limit=3,
    )
    res_6mo = compiler.execute(plan_6mo)
    assert res_6mo["error"] is None
    assert res_6mo["data"] == [
        {"item_description": "Prod A", "total_bottles": 280},
        {"item_description": "Prod C", "total_bottles": 120},
        {"item_description": "Prod B", "total_bottles": 50},
    ]

    # Valid last_n_days=30 on pl.Datetime
    df_dt = df_date.with_columns(pl.col("date").cast(pl.Datetime))
    compiler_dt = PolarsCompiler(df_dt.lazy(), partition, {"semantic_types": {}})
    plan_30d = QueryPlan(
        filters=[FilterSpec(column="date", op="last_n_days", value=30)],
        group_by=["item_description"],
        aggregations=[AggregationSpec(op="sum", column="bottles_sold", alias="total_bottles")],
        sort_by=[SortSpec(column="total_bottles", descending=True)],
    )
    res_30d = compiler_dt.execute(plan_30d)
    assert res_30d["error"] is None
    assert res_30d["data"] == [
        {"item_description": "Prod C", "total_bottles": 120},
        {"item_description": "Prod A", "total_bottles": 80},
    ]

    # All-null date column returns 0 rows safely without crashing
    df_null = pl.DataFrame(
        {
            "date": pl.Series("date", [None, None], dtype=pl.Date),
            "item_description": ["Prod A", "Prod B"],
            "bottles_sold": [10, 20],
        }
    )
    compiler_null = PolarsCompiler(df_null.lazy(), partition, {"semantic_types": {}})
    res_null = compiler_null.execute(plan_6mo)
    assert res_null["error"] is None
    assert res_null["data"] == []


def test_unaggregated_dump_guard_and_repair(tmp_path):
    csv_path = tmp_path / "mini_sales.csv"
    rows = [
        {"date": "2017-10-18", "item_description": f"OldItem{i}", "bottles_sold": 1}
        for i in range(25)
    ] + [
        {"date": "2020-05-01", "item_description": "Fireball", "bottles_sold": 500},
        {"date": "2020-09-30", "item_description": "Fireball", "bottles_sold": 300},
        {"date": "2020-07-01", "item_description": "Titos", "bottles_sold": 400},
        {"date": "2020-08-01", "item_description": "Black Velvet", "bottles_sold": 250},
    ]
    pl.DataFrame(rows).write_csv(csv_path)

    from agents.analyst_agent import _detect_unaggregated_analytical_dump

    bad_plan = QueryPlan(
        filters=[FilterSpec(column="date", op="eq", value="2017-10-18")],
        group_by=[],
        aggregations=[],
        sort_by=[],
        limit=None,
    )
    good_plan = QueryPlan(
        filters=[FilterSpec(column="date", op="last_n_months", value=6)],
        group_by=["item_description"],
        aggregations=[AggregationSpec(op="sum", column="bottles_sold", alias="total_bottles")],
        sort_by=[SortSpec(column="total_bottles", descending=True)],
        limit=3,
    )

    assert _detect_unaggregated_analytical_dump(
        "top3 produto no ultimo semestre por quantidade de vendas", bad_plan, 5000
    ) is not None
    assert _detect_unaggregated_analytical_dump(
        "quali sono i top 3 prodotti più venduti?", bad_plan, 50
    ) is not None
    assert _detect_unaggregated_analytical_dump(
        "top3 produto no ultimo semestre por quantidade de vendas", good_plan, 3
    ) is None
    raw_preview_plan = QueryPlan(select_columns=["date", "item_description"], limit=10)
    assert _detect_unaggregated_analytical_dump("mostre 10 linhas do dataset", raw_preview_plan, 10) is None

    de = DataEngine()
    fake_llm = _ScriptedFakeLLM([bad_plan, good_plan])
    agent = AnalystAgent(data_engine=de, llm_client=fake_llm)
    res = asyncio.run(
        agent.plan_and_execute(
            "top3 produto no ultimo semestre por quantidade de vendas", str(csv_path)
        )
    )
    assert res["error"] is None
    assert len(fake_llm.calls) == 2
    assert len(res["data"]) == 3
    assert res["data"][0] == {"item_description": "Fireball", "total_bottles": 800}


def test_large_file_catalog_uses_global_date_range():
    dates = [date(2012, 1, 1) + timedelta(days=i % 2000) for i in range(10000)] + [
        date(2020, 9, 30) for _ in range(2000)
    ]
    df = pl.DataFrame(
        {
            "date": dates,
            "item_description": ["Prod A"] * 12000,
            "bottles_sold": [1] * 12000,
            "ano": [d.year for d in dates],
        }
    )
    de = DataEngine()
    metadata = {"semantic_types": {"date": "TEMPORAL", "item_description": "CATEGORICAL", "bottles_sold": "NUMERIC", "ano": "DERIVED"}}
    _, _, catalog, partition, row_count = de._build_profiles_and_catalog(
        df.lazy(), metadata, file_size=600 * 1024 * 1024
    )
    assert row_count == 12000
    assert partition["row_count"] == 12000
    assert "rows=12000" in catalog
    assert "2020-09-30" in catalog
    assert "2012..2020" in catalog
