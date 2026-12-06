import os
import json
import pytest
import polars as pl

from engines.data_engine import DataEngine


VENDAS_PATH = os.path.join(os.path.dirname(__file__), "../uploads/vendas_complexas_100k.csv")
LIQUOR_10K_PATH = os.path.join(os.path.dirname(__file__), "../uploads/Liquor_Sales_10k.csv")


def test_query_plan_schema_and_grammar_builder():
    from schemas.query_plan import QueryPlan
    from engines.grammar_builder import build_dataset_json_schema, build_dataset_gbnf

    eng = DataEngine()
    assert eng.load_data(VENDAS_PATH) is True
    partition = eng.get_schema_partition()

    schema = build_dataset_json_schema(partition)
    assert isinstance(schema, dict)
    schema_str = json.dumps(schema)
    assert "valor_bruto" in schema_str
    assert "order_date" in schema_str

    gbnf = build_dataset_gbnf(partition)
    assert "root ::=" in gbnf
    assert "valor_bruto" in gbnf
    assert "order_date" in gbnf

    # Valid QueryPlan construction
    plan = QueryPlan(
        derived_columns=[
            {
                "name": "lucro_liquido",
                "op": "sub",
                "left": "valor_bruto",
                "right": "valor_desconto",
            }
        ],
        filters=[{"column": "status_pedido", "op": "eq", "value": "Delivered"}],
        group_by=["status_pedido"],
        aggregations=[{"op": "sum", "column": "lucro_liquido", "alias": "total_lucro"}],
        sort_by=[{"column": "total_lucro", "descending": True}],
        limit=10,
    )
    assert plan.aggregations[0].alias == "total_lucro"


def test_polars_compiler_executes_complex_vendas_queries_against_oracle():
    from schemas.query_plan import QueryPlan
    from engines.polars_compiler import PolarsCompiler

    eng = DataEngine()
    assert eng.load_data(VENDAS_PATH) is True
    compiler = PolarsCompiler(eng.df, eng.get_schema_partition(), eng.metadata)

    # 1. Net profit (valor_bruto - valor_desconto - valor_frete) by status_pedido
    plan = QueryPlan(
        derived_columns=[
            {"name": "bruto_menos_desc", "op": "sub", "left": "valor_bruto", "right": "valor_desconto"},
            {"name": "lucro_liquido", "op": "sub", "left": "bruto_menos_desc", "right": "valor_frete"},
        ],
        group_by=["status_pedido"],
        aggregations=[{"op": "sum", "column": "lucro_liquido", "alias": "total_lucro"}],
        sort_by=[{"column": "total_lucro", "descending": True}],
        limit=10,
    )
    res = compiler.execute(plan)
    assert res["error"] is None
    oracle = (
        eng.df.with_columns(
            (pl.col("valor_bruto") - pl.col("valor_desconto") - pl.col("valor_frete")).alias("lucro")
        )
        .group_by("status_pedido")
        .agg(pl.col("lucro").sum().alias("total_lucro"))
        .sort("total_lucro", descending=True)
        .collect()
        .to_dicts()
    )
    assert len(res["data"]) == len(oracle)
    assert abs(res["data"][0]["total_lucro"] - oracle[0]["total_lucro"]) < 1e-4

    # 2. Date diff in days (delivery_date - order_date) where delivery_date is not null
    plan_days = QueryPlan(
        derived_columns=[
            {"name": "dias_entrega", "op": "date_diff_days", "left": "delivery_date", "right": "order_date"}
        ],
        filters=[{"column": "delivery_date", "op": "is_not_null"}],
        aggregations=[{"op": "mean", "column": "dias_entrega", "alias": "media_dias"}],
    )
    res_days = compiler.execute(plan_days)
    assert res_days["error"] is None
    oracle_days = (
        eng.df.filter(pl.col("delivery_date").is_not_null())
        .select((pl.col("delivery_date") - pl.col("order_date")).dt.total_days().mean().alias("media_dias"))
        .collect()
        .to_dicts()[0]["media_dias"]
    )
    assert abs(res_days["data"][0]["media_dias"] - oracle_days) < 1e-4

    # 3. Safe division by zero -> null, not crash
    plan_div = QueryPlan(
        derived_columns=[
            {"name": "zero_col", "op": "sub", "left": "valor_bruto", "right": "valor_bruto"},
            {"name": "ratio", "op": "div", "left": "valor_frete", "right": "zero_col"},
        ],
        aggregations=[{"op": "mean", "column": "ratio", "alias": "avg_ratio"}],
    )
    res_div = compiler.execute(plan_div)
    assert res_div["error"] is None
    assert res_div["data"][0]["avg_ratio"] is None


def test_polars_compiler_liquor_10k_contains_ci_corr_and_stage_a_b_checks():
    from schemas.query_plan import QueryPlan
    from engines.polars_compiler import PolarsCompiler

    eng = DataEngine()
    assert eng.load_data(LIQUOR_10K_PATH) is True
    compiler = PolarsCompiler(eng.df, eng.get_schema_partition(), eng.metadata)

    # Case-insensitive contains + sum
    plan_vodka = QueryPlan(
        filters=[{"column": "category_name", "op": "contains_ci", "value": "vodka"}],
        aggregations=[{"op": "sum", "column": "bottles_sold", "alias": "total_vodka"}],
    )
    res_vodka = compiler.execute(plan_vodka)
    assert res_vodka["error"] is None
    assert res_vodka["data"][0]["total_vodka"] > 0

    # Pearson correlation
    plan_corr = QueryPlan(
        aggregations=[
            {"op": "corr", "column": "state_bottle_cost", "column_b": "bottles_sold", "alias": "corr_val"}
        ]
    )
    res_corr = compiler.execute(plan_corr)
    assert res_corr["error"] is None
    assert -1.0 <= res_corr["data"][0]["corr_val"] <= 1.0

    # Stage A: Reject SUM on ID column (store_number / invoice_item_number)
    bad_plan = QueryPlan(
        aggregations=[{"op": "sum", "column": "invoice_item_number", "alias": "bad_sum"}]
    )
    bad_res = compiler.execute(bad_plan)
    assert bad_res["error"] is not None

    # Stage B: Predicate-relaxation counter-example on typo
    eng_v = DataEngine()
    assert eng_v.load_data(VENDAS_PATH) is True
    comp_v = PolarsCompiler(eng_v.df, eng_v.get_schema_partition(), eng_v.metadata)
    typo_plan = QueryPlan(
        filters=[{"column": "status_pedido", "op": "eq", "value": "Delivred"}],
        aggregations=[{"op": "count", "column": "*", "alias": "cnt"}],
    )
    res_typo = comp_v.execute(typo_plan)
    assert res_typo.get("zero_row_diagnostic") is not None
    diag = res_typo["zero_row_diagnostic"]
    assert diag["offending_filter"]["column"] == "status_pedido"
    assert "Delivered" in diag["suggestions"]


def test_stats_dossier_and_chart_mapper():
    from schemas.query_plan import QueryPlan
    from engines.stats_dossier import compute_statistical_dossier
    from engines.chart_mapper import map_plan_to_chart_schema

    df = pl.DataFrame({
        "mes_ano": ["2024-01", "2024-02", "2024-03", "2024-04"],
        "total_vendas": [100.0, 120.0, 140.0, 300.0],
    })
    plan = QueryPlan(
        group_by=["mes_ano"],
        aggregations=[{"op": "sum", "column": "valor_bruto", "alias": "total_vendas"}],
        sort_by=[{"column": "mes_ano", "descending": False}],
        chart_override="line",
    )
    dossier = compute_statistical_dossier(df, plan)
    assert dossier["row_count"] == 4
    assert dossier["metrics"]["total_vendas"]["max"] == 300.0
    assert dossier["metrics"]["total_vendas"]["max_key"] == "2024-04"
    assert "trend" in dossier

    chart = map_plan_to_chart_schema(plan, df, user_query="plotar grafico de linha")
    assert chart["chart_type"] == "line"
    assert chart["x_axis"] == "mes_ano"
    assert chart["y_axis"] == "total_vendas"
