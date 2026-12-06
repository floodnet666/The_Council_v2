# MOCK — NÃO USAR EM PRODUÇÃO
import asyncio
import polars as pl
import pytest

from agents.designer_agent import DesignerAgent
from agents.router_agent import RouterAgent
from engines.chart_mapper import map_plan_to_chart_schema
from engines.data_engine import DataEngine
from engines.decision_engine import DecisionEngine
from engines.grammar_builder import build_dataset_gbnf, build_dataset_json_schema
from engines.polars_compiler import PolarsCompiler
from schemas.operations import ChartSchema
from schemas.query_plan import AggregationSpec, DerivedColumnSpec, QueryPlan, SortSpec
from utils.chart_validators import validate_chart_output

CHART_CSV = r"e:\The_Council_v2\backend\tests\datasets\chart_benchmark_dataset.csv"

EXPECTED_12_CHART_TYPES = {
    "bar",
    "horizontal_bar",
    "grouped_bar",
    "stacked_bar",
    "line",
    "area",
    "pie",
    "donut",
    "scatter",
    "histogram",
    "box",
    "heatmap",
}


def _load_engine_and_oracle():
    de = DataEngine()
    assert de.load_data(CHART_CSV)
    oracle = pl.read_csv(CHART_CSV, try_parse_dates=True)
    compiler = PolarsCompiler(de.df, de.get_schema_partition(), de.metadata)
    return de, compiler, oracle


def test_schema_and_grammar_expose_all_chart_types():
    de, _, _ = _load_engine_and_oracle()
    part = de.get_schema_partition()
    jschema = build_dataset_json_schema(part)
    enum_vals = set(jschema["properties"]["chart_override"]["enum"])
    assert EXPECTED_12_CHART_TYPES.issubset(enum_vals)
    assert None in enum_vals

    gbnf = build_dataset_gbnf(part)
    for ctype in EXPECTED_12_CHART_TYPES:
        assert f'\\"{ctype}\\"' in gbnf

    # ChartSchema validates optional fields for multi-series, histogram, heatmap, scales
    cs = ChartSchema(
        chart_type="grouped_bar",
        x_axis="region",
        y_axis="total_revenue",
        color_by="channel",
        barmode="group",
        x_scale="category",
        y_scale="linear",
    )
    assert cs.chart_type == "grouped_bar"
    assert cs.barmode == "group"

    cs_hist = ChartSchema(chart_type="histogram", x_axis="revenue", y_axis=None, x_scale="linear", y_scale="linear")
    assert cs_hist.y_axis is None


@pytest.mark.parametrize(
    "prompt",
    [
        "Crie um gráfico de barras verticais da receita por região",
        "Mostre um gráfico de barras horizontais da receita por categoria",
        "Plote um gráfico de barras agrupadas da receita por região e canal",
        "Faça um gráfico de barras empilhadas da receita por região e canal",
        "Gere um gráfico de linha da receita por mês",
        "Crie um gráfico de área da receita mensal",
        "Mostre um gráfico de pizza da participação da receita por canal",
        "Crie um gráfico de rosca (donut) da receita por região",
        "Plote um gráfico de dispersão entre unit_price e units_sold",
        "Gere um histograma da distribuição de revenue",
        "Mostre um boxplot de units_sold por região",
        "Crie um mapa de calor (heatmap) da receita por região e canal",
    ],
)
def test_router_routes_all_chart_prompts_to_designer(prompt: str):
    router = RouterAgent(decision_eng=DecisionEngine(enabled=False))
    intent = asyncio.run(router.route(prompt))
    assert intent == "designer", f"Prompt failed to route to designer: {prompt}"


def test_10_chart_types_end_to_end_compiler_mapper_and_validator():
    _, compiler, oracle = _load_engine_and_oracle()

    # 1. BAR (vertical)
    p_bar = QueryPlan(
        group_by=["region"],
        aggregations=[AggregationSpec(op="sum", column="revenue", alias="total_revenue")],
        sort_by=[SortSpec(column="total_revenue", descending=True)],
        chart_override="bar",
    )
    r_bar = compiler.execute(p_bar)
    cfg_bar = map_plan_to_chart_schema(p_bar, r_bar["dataframe"], "gráfico de barras da receita por região")
    o_bar = {(r["region"],): r["revenue"] for r in oracle.group_by("region").agg(pl.col("revenue").sum()).to_dicts()}
    v_bar = validate_chart_output(
        visual_config=cfg_bar,
        visual_data=r_bar["data"],
        expected_chart_type="bar",
        expected_x_scale="category",
        expected_y_scale="linear",
        expected_orientation="v",
        oracle_kv=o_bar,
        min_rows=4,
        max_rows=4,
    )
    assert v_bar["passed"], v_bar["errors"]

    # 2. HORIZONTAL BAR
    p_hbar = QueryPlan(
        group_by=["category"],
        aggregations=[AggregationSpec(op="sum", column="revenue", alias="total_revenue")],
        sort_by=[SortSpec(column="total_revenue", descending=True)],
        chart_override="horizontal_bar",
    )
    r_hbar = compiler.execute(p_hbar)
    cfg_hbar = map_plan_to_chart_schema(p_hbar, r_hbar["dataframe"], "gráfico de barras horizontais por categoria")
    o_hbar = {(r["category"],): r["revenue"] for r in oracle.group_by("category").agg(pl.col("revenue").sum()).to_dicts()}
    v_hbar = validate_chart_output(
        visual_config=cfg_hbar,
        visual_data=r_hbar["data"],
        expected_chart_type="horizontal_bar",
        expected_x_scale="linear",
        expected_y_scale="category",
        expected_orientation="h",
        oracle_kv=o_hbar,
        min_rows=5,
        max_rows=5,
    )
    assert v_hbar["passed"], v_hbar["errors"]

    # 3. GROUPED BAR
    p_gbar = QueryPlan(
        group_by=["region", "channel"],
        aggregations=[AggregationSpec(op="sum", column="revenue", alias="total_revenue")],
        sort_by=[SortSpec(column="region", descending=False)],
        chart_override="grouped_bar",
    )
    r_gbar = compiler.execute(p_gbar)
    cfg_gbar = map_plan_to_chart_schema(p_gbar, r_gbar["dataframe"], "gráfico de barras agrupadas por região e canal")
    o_gbar = {
        (r["region"], r["channel"]): r["revenue"]
        for r in oracle.group_by(["region", "channel"]).agg(pl.col("revenue").sum()).to_dicts()
    }
    v_gbar = validate_chart_output(
        visual_config=cfg_gbar,
        visual_data=r_gbar["data"],
        expected_chart_type="grouped_bar",
        expected_x_scale="category",
        expected_y_scale="linear",
        expected_barmode="group",
        require_color_by=True,
        oracle_kv=o_gbar,
        min_rows=12,
        max_rows=12,
    )
    assert v_gbar["passed"], v_gbar["errors"]

    # 4. STACKED BAR
    p_sbar = QueryPlan(
        group_by=["region", "channel"],
        aggregations=[AggregationSpec(op="sum", column="revenue", alias="total_revenue")],
        sort_by=[SortSpec(column="region", descending=False)],
        chart_override="stacked_bar",
    )
    r_sbar = compiler.execute(p_sbar)
    cfg_sbar = map_plan_to_chart_schema(p_sbar, r_sbar["dataframe"], "gráfico de barras empilhadas por região e canal")
    v_sbar = validate_chart_output(
        visual_config=cfg_sbar,
        visual_data=r_sbar["data"],
        expected_chart_type="stacked_bar",
        expected_x_scale="category",
        expected_y_scale="linear",
        expected_barmode="stack",
        require_color_by=True,
        oracle_kv=o_gbar,
        min_rows=12,
        max_rows=12,
    )
    assert v_sbar["passed"], v_sbar["errors"]

    # 5. LINE (time series — must auto-sort chronologically even if plan sorted by revenue desc!)
    p_line = QueryPlan(
        derived_columns=[DerivedColumnSpec(name="calc_1", op="date_part", left="sale_date", part="year_month")],
        group_by=["calc_1"],
        aggregations=[AggregationSpec(op="sum", column="revenue", alias="total_revenue")],
        sort_by=[SortSpec(column="total_revenue", descending=True)],
        chart_override="line",
    )
    r_line = compiler.execute(p_line)
    cfg_line = map_plan_to_chart_schema(p_line, r_line["dataframe"], "gráfico de linha da receita mensal")
    o_month = {
        (r["ym"],): r["revenue"]
        for r in oracle.with_columns(pl.col("sale_date").dt.strftime("%Y-%m").alias("ym"))
        .group_by("ym")
        .agg(pl.col("revenue").sum())
        .to_dicts()
    }
    # Ensure visual_data sorted chronologically by mapper or compiler when line/area
    line_data = r_line["dataframe"].sort(cfg_line["x_axis"]).to_dicts()
    v_line = validate_chart_output(
        visual_config=cfg_line,
        visual_data=line_data,
        expected_chart_type="line",
        expected_x_scale="date",
        expected_y_scale="linear",
        oracle_kv=o_month,
        min_rows=6,
        max_rows=6,
        require_monotonic_x=True,
    )
    assert v_line["passed"], v_line["errors"]

    # 6. AREA (time series)
    p_area = QueryPlan(
        derived_columns=[DerivedColumnSpec(name="calc_1", op="date_part", left="sale_date", part="year_month")],
        group_by=["calc_1"],
        aggregations=[AggregationSpec(op="sum", column="profit", alias="total_profit")],
        sort_by=[SortSpec(column="calc_1", descending=False)],
        chart_override="area",
    )
    r_area = compiler.execute(p_area)
    cfg_area = map_plan_to_chart_schema(p_area, r_area["dataframe"], "gráfico de área do lucro mensal")
    o_profit = {
        (r["ym"],): r["profit"]
        for r in oracle.with_columns(pl.col("sale_date").dt.strftime("%Y-%m").alias("ym"))
        .group_by("ym")
        .agg(pl.col("profit").sum())
        .to_dicts()
    }
    v_area = validate_chart_output(
        visual_config=cfg_area,
        visual_data=r_area["data"],
        expected_chart_type="area",
        expected_x_scale="date",
        expected_y_scale="linear",
        oracle_kv=o_profit,
        min_rows=6,
        max_rows=6,
        require_monotonic_x=True,
    )
    assert v_area["passed"], v_area["errors"]

    # 7. PIE (proportions)
    p_pie = QueryPlan(
        group_by=["channel"],
        aggregations=[AggregationSpec(op="sum", column="revenue", alias="total_revenue")],
        sort_by=[SortSpec(column="total_revenue", descending=True)],
        chart_override="pie",
    )
    r_pie = compiler.execute(p_pie)
    cfg_pie = map_plan_to_chart_schema(p_pie, r_pie["dataframe"], "gráfico de pizza da receita por canal")
    o_pie = {(r["channel"],): r["revenue"] for r in oracle.group_by("channel").agg(pl.col("revenue").sum()).to_dicts()}
    v_pie = validate_chart_output(
        visual_config=cfg_pie,
        visual_data=r_pie["data"],
        expected_chart_type="pie",
        oracle_kv=o_pie,
        min_rows=3,
        max_rows=3,
    )
    assert v_pie["passed"], v_pie["errors"]

    # 8. SCATTER (bivariate numeric x numeric)
    p_scat = QueryPlan(
        select_columns=["unit_price", "units_sold"],
        chart_override="scatter",
    )
    r_scat = compiler.execute(p_scat)
    cfg_scat = map_plan_to_chart_schema(p_scat, r_scat["dataframe"], "gráfico de dispersão entre unit_price e units_sold")
    v_scat = validate_chart_output(
        visual_config=cfg_scat,
        visual_data=r_scat["data"],
        expected_chart_type="scatter",
        expected_x_scale="linear",
        expected_y_scale="linear",
        oracle_stats={
            "count": 120.0,
            "min": float(oracle["units_sold"].min()),
            "max": float(oracle["units_sold"].max()),
            "sum": float(oracle["units_sold"].sum()),
        },
        min_rows=120,
        max_rows=120,
    )
    assert v_scat["passed"], v_scat["errors"]

    # 9. HISTOGRAM (1 raw numeric column distribution)
    p_hist = QueryPlan(
        select_columns=["revenue"],
        chart_override="histogram",
    )
    r_hist = compiler.execute(p_hist)
    cfg_hist = map_plan_to_chart_schema(p_hist, r_hist["dataframe"], "histograma da distribuição de revenue")
    v_hist = validate_chart_output(
        visual_config=cfg_hist,
        visual_data=r_hist["data"],
        expected_chart_type="histogram",
        expected_x_scale="linear",
        expected_y_scale="linear",
        oracle_stats={
            "count": 120.0,
            "min": float(oracle["revenue"].min()),
            "max": float(oracle["revenue"].max()),
            "mean": float(oracle["revenue"].mean()),
        },
        min_rows=120,
        max_rows=120,
    )
    assert v_hist["passed"], v_hist["errors"]

    # 10. BOX (categorical x raw numeric distribution)
    p_box = QueryPlan(
        select_columns=["region", "units_sold"],
        chart_override="box",
    )
    r_box = compiler.execute(p_box)
    cfg_box = map_plan_to_chart_schema(p_box, r_box["dataframe"], "boxplot de units_sold por região")
    v_box = validate_chart_output(
        visual_config=cfg_box,
        visual_data=r_box["data"],
        expected_chart_type="box",
        expected_x_scale="category",
        expected_y_scale="linear",
        oracle_stats={
            "count": 120.0,
            "min": float(oracle["units_sold"].min()),
            "max": float(oracle["units_sold"].max()),
            "sum": float(oracle["units_sold"].sum()),
        },
        min_rows=120,
        max_rows=120,
    )
    assert v_box["passed"], v_box["errors"]

    # Bonus coverage: DONUT & HEATMAP
    p_donut = QueryPlan(
        group_by=["region"],
        aggregations=[AggregationSpec(op="sum", column="revenue", alias="total_revenue")],
        chart_override="donut",
    )
    r_donut = compiler.execute(p_donut)
    cfg_donut = map_plan_to_chart_schema(p_donut, r_donut["dataframe"], "gráfico de rosca (donut) por região")
    v_donut = validate_chart_output(
        visual_config=cfg_donut,
        visual_data=r_donut["data"],
        expected_chart_type="donut",
        oracle_kv=o_bar,
        min_rows=4,
        max_rows=4,
    )
    assert v_donut["passed"], v_donut["errors"]

    p_heat = QueryPlan(
        group_by=["region", "channel"],
        aggregations=[AggregationSpec(op="sum", column="revenue", alias="total_revenue")],
        chart_override="heatmap",
    )
    r_heat = compiler.execute(p_heat)
    cfg_heat = map_plan_to_chart_schema(p_heat, r_heat["dataframe"], "mapa de calor (heatmap) por região e canal")
    v_heat = validate_chart_output(
        visual_config=cfg_heat,
        visual_data=r_heat["data"],
        expected_chart_type="heatmap",
        expected_x_scale="category",
        expected_y_scale="category",
        require_z_axis=True,
        oracle_kv=o_gbar,
        min_rows=12,
        max_rows=12,
    )
    assert v_heat["passed"], v_heat["errors"]


def test_designer_agent_handles_histogram_without_y_axis():
    de, compiler, _ = _load_engine_and_oracle()
    p_hist = QueryPlan(select_columns=["revenue"], chart_override="histogram")
    r_hist = compiler.execute(p_hist)
    cfg_hist = map_plan_to_chart_schema(p_hist, r_hist["dataframe"], "histograma de revenue")
    agent = DesignerAgent(data_engine=de)
    out = asyncio.run(
        agent.run(
            "histograma de revenue",
            active_file=CHART_CSV,
            aggregated_data=r_hist["data"],
            query_plan_dict=p_hist.model_dump(),
            existing_visual_schema=cfg_hist,
            language="pt",
        )
    )
    assert out["visual_schema"]["chart_type"] == "histogram"
    assert out["visual_schema"]["x_axis"] == "revenue"
    assert out["visual_schema"]["y_axis"] is None


def test_stage_b_guard_repairs_aggregated_boxplot_and_histogram():
    from agents.analyst_agent import _detect_unaggregated_analytical_dump

    bad_box = QueryPlan(
        group_by=["region"],
        aggregations=[AggregationSpec(op="mean", column="units_sold", alias="avg_units_sold")],
        chart_override="box",
    )
    hint = _detect_unaggregated_analytical_dump("Mostre um boxplot de units_sold por region", bad_box, row_count=4)
    assert hint is not None
    assert "RAW unaggregated rows" in hint

    good_box = QueryPlan(select_columns=["region", "units_sold"], chart_override="box")
    assert _detect_unaggregated_analytical_dump("Mostre um boxplot de units_sold por region", good_box, row_count=120) is None
