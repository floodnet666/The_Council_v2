"""
Live 10-Chart-Type Precision & Scale Benchmark for The Council v2.
Sends 10 real HTTP POST /chat prompts against chart_benchmark_dataset.csv
and validates chart_type, axis mapping, dtypes, scales, monotonicity,
compositional sums, and exact numbers against independent Polars oracles.

Run: uv --directory e:\The_Council_v2\backend run python scripts/run_chart_10_types_benchmark.py
"""
import argparse
from datetime import datetime
import json
import os
import sys
import time
from typing import Any, Dict, List, Optional

import httpx
import plotly.graph_objects as go
import polars as pl

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils.chart_validators import validate_chart_output

BASE_URL = os.getenv("COUNCIL_API_URL", "http://127.0.0.1:8000")
CHART_CSV = r"e:\The_Council_v2\backend\tests\datasets\chart_benchmark_dataset.csv"
SERIES_PALETTE = [
    "#38bdf8",
    "#a1a1aa",
    "#34d399",
    "#f59e0b",
    "#f472b6",
    "#818cf8",
    "#e4e4e7",
]


def _group_rows_by_series(data: List[Dict[str, Any]], series_col: str) -> List[tuple]:
    groups: Dict[str, List[Dict[str, Any]]] = {}
    for row in data:
        k = str(row.get(series_col, "N/A"))
        groups.setdefault(k, []).append(row)
    return list(groups.items())


def render_chart_png(
    visual_config: Optional[Dict[str, Any]],
    visual_data: List[Dict[str, Any]],
    out_path: str,
    *,
    case_id: str,
    prompt: str,
    passed: bool,
) -> Optional[str]:
    """Mirror ChartRenderer.tsx (buildPlotlySpec) and save a high-res audit PNG."""
    if not visual_config or not visual_data:
        return None

    ctype = visual_config.get("chart_type", "bar")
    x_col = visual_config.get("x_axis")
    y_col = visual_config.get("y_axis")
    color_col = visual_config.get("color_by")
    z_col = visual_config.get("z_axis")
    x_scale = visual_config.get("x_scale")
    y_scale = visual_config.get("y_scale")

    traces: List[Dict[str, Any]] = []
    layout_overrides: Dict[str, Any] = {}

    if ctype in ("pie", "donut"):
        traces.append({
            "type": "pie",
            "name": visual_config.get("title") or "Data",
            "labels": [r.get(x_col) for r in visual_data],
            "values": [r.get(y_col) for r in visual_data] if y_col else [],
            "hole": 0.45 if ctype == "donut" else 0.0,
            "marker": {"colors": SERIES_PALETTE},
            "textinfo": "label+percent+value",
        })
    elif ctype == "horizontal_bar":
        x_vals = [float(r.get(y_col)) for r in visual_data] if y_col else []
        max_x = max(x_vals) if x_vals else 1.0
        traces.append({
            "type": "bar",
            "orientation": "h",
            "name": visual_config.get("title") or "Data",
            "x": x_vals,
            "y": [r.get(x_col) for r in visual_data],
            "marker": {"color": "#38bdf8", "opacity": 0.88},
            "text": [f"{v:,.2f}" for v in x_vals] if y_col else None,
            "textposition": "outside",
            "cliponaxis": False,
        })
        layout_overrides["xaxis"] = {
            "title": {"text": y_col or ""},
            "type": x_scale or "linear",
            "range": [0, max_x * 1.18],
        }
        layout_overrides["yaxis"] = {"title": {"text": x_col or ""}, "type": y_scale or "category", "automargin": True}
    elif ctype in ("grouped_bar", "stacked_bar"):
        layout_overrides["barmode"] = visual_config.get("barmode") or ("stack" if ctype == "stacked_bar" else "group")
        if color_col:
            for idx, (series_name, rows) in enumerate(_group_rows_by_series(visual_data, color_col)):
                traces.append({
                    "type": "bar",
                    "name": series_name,
                    "x": [r.get(x_col) for r in rows],
                    "y": [r.get(y_col) for r in rows] if y_col else [],
                    "marker": {"color": SERIES_PALETTE[idx % len(SERIES_PALETTE)], "opacity": 0.88},
                })
        else:
            traces.append({
                "type": "bar",
                "name": visual_config.get("title") or "Data",
                "x": [r.get(x_col) for r in visual_data],
                "y": [r.get(y_col) for r in visual_data] if y_col else [],
                "marker": {"color": "#38bdf8", "opacity": 0.88},
            })
    elif ctype in ("line", "area"):
        is_area = ctype == "area"
        if color_col:
            for idx, (series_name, rows) in enumerate(_group_rows_by_series(visual_data, color_col)):
                traces.append({
                    "type": "scatter",
                    "mode": "lines" if is_area else "lines+markers",
                    "fill": ("tozeroy" if idx == 0 else "tonexty") if is_area else None,
                    "name": series_name,
                    "x": [r.get(x_col) for r in rows],
                    "y": [r.get(y_col) for r in rows] if y_col else [],
                    "line": {"color": SERIES_PALETTE[idx % len(SERIES_PALETTE)], "width": 2.5},
                })
        else:
            traces.append({
                "type": "scatter",
                "mode": "lines+markers" if not is_area else "lines",
                "fill": "tozeroy" if is_area else None,
                "name": visual_config.get("title") or "Data",
                "x": [r.get(x_col) for r in visual_data],
                "y": [r.get(y_col) for r in visual_data] if y_col else [],
                "line": {"color": "#38bdf8", "width": 2.5},
                "marker": {"size": 7, "color": "#e4e4e7"},
            })
    elif ctype == "scatter":
        traces.append({
            "type": "scatter",
            "mode": "markers",
            "name": visual_config.get("title") or "Data",
            "x": [r.get(x_col) for r in visual_data],
            "y": [r.get(y_col) for r in visual_data] if y_col else [],
            "marker": {"size": 8, "color": "#38bdf8", "opacity": 0.78},
        })
    elif ctype == "histogram":
        traces.append({
            "type": "histogram",
            "name": visual_config.get("title") or x_col,
            "x": [r.get(x_col) for r in visual_data],
            "marker": {"color": "#38bdf8", "opacity": 0.85, "line": {"color": "#0a0a0a", "width": 1}},
        })
        layout_overrides["yaxis"] = {"title": {"text": "Frequência"}, "type": y_scale or "linear"}
    elif ctype == "box":
        traces.append({
            "type": "box",
            "name": visual_config.get("title") or y_col or x_col,
            "x": [r.get(x_col) for r in visual_data] if x_col != y_col else None,
            "y": [r.get(y_col) for r in visual_data] if y_col else [r.get(x_col) for r in visual_data],
            "boxpoints": "outliers",
            "marker": {"color": "#38bdf8"},
            "line": {"color": "#e4e4e7"},
        })
    elif ctype == "heatmap":
        traces.append({
            "type": "heatmap",
            "name": visual_config.get("title") or z_col or "Heatmap",
            "x": [r.get(x_col) for r in visual_data],
            "y": [r.get(y_col) for r in visual_data] if y_col else [],
            "z": [r.get(z_col) for r in visual_data] if z_col else [],
            "colorscale": "Viridis",
        })
    else:
        traces.append({
            "type": "bar",
            "orientation": "v",
            "name": visual_config.get("title") or "Data",
            "x": [r.get(x_col) for r in visual_data],
            "y": [r.get(y_col) for r in visual_data] if y_col else [],
            "marker": {"color": "#38bdf8", "opacity": 0.88},
            "text": [f"{float(r.get(y_col)):,.2f}" for r in visual_data] if y_col else None,
            "textposition": "outside",
        })

    badge = "PASS" if passed else "FAIL"
    meta_sub = f"type={ctype} | x={x_col}({x_scale}) | y={y_col}({y_scale}) | rows={len(visual_data)} | [{badge}]"
    title_text = f"<b>[{case_id}] {visual_config.get('title') or ctype}</b><br><sup>{prompt} — {meta_sub}</sup>"

    is_radial = ctype in ("pie", "donut")
    layout: Dict[str, Any] = {
        "title": {"text": title_text, "font": {"size": 14, "color": "#e4e4e7"}, "x": 0.03},
        "width": 1040,
        "height": 560,
        "margin": {"l": 85, "r": 55, "t": 85, "b": 65},
        "paper_bgcolor": "#0a0a0a",
        "plot_bgcolor": "#111113",
        "font": {"color": "#d4d4d8", "family": "Inter, Arial, sans-serif", "size": 12},
        "legend": {"bgcolor": "rgba(24,24,27,0.8)", "bordercolor": "#27272a", "borderwidth": 1},
    }
    if "barmode" in layout_overrides:
        layout["barmode"] = layout_overrides["barmode"]
    if not is_radial:
        xaxis = {
            "title": {"text": x_col or ""},
            "gridcolor": "rgba(255,255,255,0.08)",
            "zerolinecolor": "rgba(255,255,255,0.15)",
            "automargin": True,
        }
        if x_scale:
            xaxis["type"] = x_scale
        if x_scale == "date" and visual_data and len(str(visual_data[0].get(x_col, ""))) == 7:
            xaxis["dtick"] = "M1"
            xaxis["tickformat"] = "%b %Y"
        xaxis.update(layout_overrides.get("xaxis", {}))

        yaxis = {
            "title": {"text": y_col or ""},
            "gridcolor": "rgba(255,255,255,0.08)",
            "zerolinecolor": "rgba(255,255,255,0.15)",
            "automargin": True,
        }
        if y_scale:
            yaxis["type"] = y_scale
        yaxis.update(layout_overrides.get("yaxis", {}))

        layout["xaxis"] = xaxis
        layout["yaxis"] = yaxis

    fig = go.Figure(data=traces, layout=layout)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    fig.write_image(out_path, format="png", width=1040, height=560, scale=2)
    return out_path


def _ask(client: httpx.Client, msg: str, sid: str) -> Dict[str, Any]:
    t0 = time.perf_counter()
    resp = client.post(
        f"{BASE_URL}/chat",
        json={"message": msg, "session_id": sid, "file_path": CHART_CSV},
        timeout=150.0,
    )
    elapsed = round(time.perf_counter() - t0, 2)
    body = resp.json() if resp.status_code == 200 else {"status": f"http_{resp.status_code}", "detail": resp.text}
    return {
        "http_status": resp.status_code,
        "status": body.get("status"),
        "agent": body.get("agent"),
        "response": body.get("response", ""),
        "visual_config": body.get("visual_config"),
        "visual_data": body.get("visual_data") or [],
        "elapsed_s": elapsed,
    }


def _build_oracles(df: pl.DataFrame) -> Dict[str, Any]:
    df_m = df.with_columns(pl.col("sale_date").dt.strftime("%Y-%m").alias("mes_ano"))
    return {
        "rev_by_region": {
            (r["region"],): r["revenue"]
            for r in df.group_by("region").agg(pl.col("revenue").sum()).to_dicts()
        },
        "rev_by_category": {
            (r["category"],): r["revenue"]
            for r in df.group_by("category").agg(pl.col("revenue").sum()).to_dicts()
        },
        "rev_by_region_channel": {
            (r["region"], r["channel"]): r["revenue"]
            for r in df.group_by(["region", "channel"]).agg(pl.col("revenue").sum()).to_dicts()
        },
        "rev_by_month": {
            (r["mes_ano"],): r["revenue"]
            for r in df_m.group_by("mes_ano").agg(pl.col("revenue").sum()).to_dicts()
        },
        "profit_by_month": {
            (r["mes_ano"],): r["profit"]
            for r in df_m.group_by("mes_ano").agg(pl.col("profit").sum()).to_dicts()
        },
        "rev_by_channel": {
            (r["channel"],): r["revenue"]
            for r in df.group_by("channel").agg(pl.col("revenue").sum()).to_dicts()
        },
        "units_stats": {
            "count": float(df.height),
            "min": float(df["units_sold"].min()),
            "max": float(df["units_sold"].max()),
            "sum": float(df["units_sold"].sum()),
            "mean": float(df["units_sold"].mean()),
        },
        "revenue_stats": {
            "count": float(df.height),
            "min": float(df["revenue"].min()),
            "max": float(df["revenue"].max()),
            "sum": float(df["revenue"].sum()),
            "mean": float(df["revenue"].mean()),
        },
        "box_medians": {
            r["region"]: float(r["units_sold"])
            for r in df.group_by("region").agg(pl.col("units_sold").median()).to_dicts()
        },
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Live 10-Chart-Type Benchmark")
    parser.add_argument("--out-prefix", default="benchmark_charts_10_report")
    args = parser.parse_args()

    oracle_df = pl.read_csv(CHART_CSV, try_parse_dates=True)
    oracles = _build_oracles(oracle_df)
    run_ts = datetime.now().strftime("%Y%m%d_%H%M%S")

    cases: List[Dict[str, Any]] = [
        {
            "id": "01_bar",
            "prompt": "Crie um gráfico de barras verticais do total de revenue por region",
            "expected_chart_type": "bar",
            "expected_x_scale": "category",
            "expected_y_scale": "linear",
            "expected_orientation": "v",
            "oracle_kv": oracles["rev_by_region"],
            "min_rows": 4,
            "max_rows": 4,
        },
        {
            "id": "02_horizontal_bar",
            "prompt": "Mostre um gráfico de barras horizontais do total de revenue por category",
            "expected_chart_type": "horizontal_bar",
            "expected_x_scale": "linear",
            "expected_y_scale": "category",
            "expected_orientation": "h",
            "oracle_kv": oracles["rev_by_category"],
            "min_rows": 5,
            "max_rows": 5,
        },
        {
            "id": "03_grouped_bar",
            "prompt": "Plote um gráfico de barras agrupadas do total de revenue por region e channel",
            "expected_chart_type": "grouped_bar",
            "expected_x_scale": "category",
            "expected_y_scale": "linear",
            "expected_barmode": "group",
            "require_color_by": True,
            "oracle_kv": oracles["rev_by_region_channel"],
            "min_rows": 12,
            "max_rows": 12,
        },
        {
            "id": "04_stacked_bar",
            "prompt": "Faça um gráfico de barras empilhadas do total de revenue por region e channel",
            "expected_chart_type": "stacked_bar",
            "expected_x_scale": "category",
            "expected_y_scale": "linear",
            "expected_barmode": "stack",
            "require_color_by": True,
            "oracle_kv": oracles["rev_by_region_channel"],
            "min_rows": 12,
            "max_rows": 12,
        },
        {
            "id": "05_line",
            "prompt": "Gere um gráfico de linha mostrando a evolução mensal do total de revenue por mes_ano",
            "expected_chart_type": "line",
            "expected_x_scale": "date",
            "expected_y_scale": "linear",
            "oracle_kv": oracles["rev_by_month"],
            "min_rows": 6,
            "max_rows": 6,
            "require_monotonic_x": True,
        },
        {
            "id": "06_area",
            "prompt": "Crie um gráfico de área mostrando a evolução mensal do total de profit por mes_ano",
            "expected_chart_type": "area",
            "expected_x_scale": "date",
            "expected_y_scale": "linear",
            "oracle_kv": oracles["profit_by_month"],
            "min_rows": 6,
            "max_rows": 6,
            "require_monotonic_x": True,
        },
        {
            "id": "07_pie",
            "prompt": "Mostre um gráfico de pizza da participação do total de revenue por channel",
            "expected_chart_type": "pie",
            "oracle_kv": oracles["rev_by_channel"],
            "min_rows": 3,
            "max_rows": 3,
        },
        {
            "id": "08_scatter",
            "prompt": "Plote um gráfico de dispersão (scatter) entre unit_price e units_sold",
            "expected_chart_type": "scatter",
            "expected_x_scale": "linear",
            "expected_y_scale": "linear",
            "oracle_stats": oracles["units_stats"],
            "min_rows": 120,
            "max_rows": 120,
        },
        {
            "id": "09_histogram",
            "prompt": "Gere um histograma da distribuição de revenue",
            "expected_chart_type": "histogram",
            "expected_x_scale": "linear",
            "expected_y_scale": "linear",
            "oracle_stats": oracles["revenue_stats"],
            "min_rows": 120,
            "max_rows": 120,
        },
        {
            "id": "10_box",
            "prompt": "Mostre um boxplot de units_sold por region",
            "expected_chart_type": "box",
            "expected_x_scale": "category",
            "expected_y_scale": "linear",
            "oracle_stats": oracles["units_stats"],
            "min_rows": 120,
            "max_rows": 120,
        },
    ]

    out_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    prints_dir = os.path.join(out_dir, "benchmark_charts_10_prints")
    os.makedirs(prints_dir, exist_ok=True)

    results: List[Dict[str, Any]] = []
    with httpx.Client() as client:
        for case in cases:
            sid = f"chart10_{case['id']}_{run_ts}"
            res = _ask(client, case["prompt"], sid)
            val = validate_chart_output(
                visual_config=res["visual_config"],
                visual_data=res["visual_data"],
                expected_chart_type=case["expected_chart_type"],
                expected_x_scale=case.get("expected_x_scale"),
                expected_y_scale=case.get("expected_y_scale"),
                expected_orientation=case.get("expected_orientation"),
                expected_barmode=case.get("expected_barmode"),
                require_color_by=case.get("require_color_by", False),
                oracle_kv=case.get("oracle_kv"),
                oracle_stats=case.get("oracle_stats"),
                min_rows=case.get("min_rows", 1),
                max_rows=case.get("max_rows"),
                require_monotonic_x=case.get("require_monotonic_x", False),
            )

            # Extra per-group median check for boxplot
            if case["id"] == "10_box" and val["passed"]:
                x_col = res["visual_config"]["x_axis"]
                y_col = res["visual_config"]["y_axis"]
                actual_df = pl.DataFrame(res["visual_data"])
                actual_meds = {
                    str(r[x_col]).strip(): float(r[y_col])
                    for r in actual_df.group_by(x_col).agg(pl.col(y_col).median()).to_dicts()
                }
                for reg, exp_med in oracles["box_medians"].items():
                    act_med = actual_meds.get(reg)
                    if act_med is None or abs(act_med - exp_med) > 0.05:
                        val["passed"] = False
                        val["errors"].append(f"Boxplot median mismatch for {reg}: actual={act_med}, expected={exp_med}")

            png_path = os.path.join(prints_dir, f"{case['id']}.png")
            saved_png = render_chart_png(
                res["visual_config"],
                res["visual_data"],
                png_path,
                case_id=case["id"],
                prompt=case["prompt"],
                passed=val["passed"],
            )

            entry = {
                "id": case["id"],
                "prompt": case["prompt"],
                "expected_type": case["expected_chart_type"],
                "passed": val["passed"],
                "errors": val["errors"],
                "elapsed_s": res["elapsed_s"],
                "visual_config": res["visual_config"],
                "row_count": len(res["visual_data"]),
                "visual_data": res["visual_data"],
                "png_path": saved_png,
            }
            results.append(entry)
            status_str = "PASS" if val["passed"] else f"FAIL {val['errors']}"
            print(
                f"[{case['id']}] {status_str} | type={val.get('chart_type')} "
                f"x={val.get('x_axis')}({val.get('x_scale')}) y={val.get('y_axis')}({val.get('y_scale')}) "
                f"color={val.get('color_by')} rows={entry['row_count']} png={os.path.basename(saved_png or '')} ({res['elapsed_s']}s)",
                flush=True,
            )

    passed_count = sum(1 for r in results if r["passed"])
    total_count = len(results)
    latencies = sorted(r["elapsed_s"] for r in results)
    p50 = latencies[len(latencies) // 2]
    p95 = latencies[min(len(latencies) - 1, int(len(latencies) * 0.95))]

    report = {
        "timestamp": run_ts,
        "dataset": CHART_CSV,
        "passed": passed_count,
        "total": total_count,
        "pass_rate": round(passed_count / total_count, 4),
        "sla": {"p50_s": p50, "p95_s": p95, "max_s": max(latencies)},
        "results": results,
    }

    md_lines = [
        f"# 10-Chart-Type Verification Benchmark Report ({run_ts})",
        "",
        f"- **Score**: **{passed_count}/{total_count} ({round(passed_count / total_count * 100, 1)}%)**",
        f"- **SLA**: `p50={p50}s`, `p95={p95}s`, `max={max(latencies)}s`",
        "",
        "| # | Tipo Esperado | Tipo Gerado | Eixos & Escalas | Linhas | Latência | Status |",
        "| :--- | :--- | :--- | :--- | ---: | ---: | :--- |",
    ]
    for r in results:
        cfg = r["visual_config"] or {}
        axes_str = f"x=`{cfg.get('x_axis')}` ({cfg.get('x_scale')}), y=`{cfg.get('y_axis')}` ({cfg.get('y_scale')})"
        if cfg.get("color_by"):
            axes_str += f", color=`{cfg.get('color_by')}`"
        if cfg.get("barmode"):
            axes_str += f", barmode=`{cfg.get('barmode')}`"
        if cfg.get("orientation"):
            axes_str += f", orient=`{cfg.get('orientation')}`"
        st = "PASS" if r["passed"] else f"FAIL: {'; '.join(r['errors'])}"
        md_lines.append(
            f"| `{r['id']}` | `{r['expected_type']}` | `{cfg.get('chart_type')}` | {axes_str} | {r['row_count']} | {r['elapsed_s']}s | {st} |"
        )

    with open(os.path.join(out_dir, f"{args.out_prefix}.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2, ensure_ascii=False)
    md_text = "\n".join(md_lines)
    with open(os.path.join(out_dir, f"{args.out_prefix}.md"), "w", encoding="utf-8") as f:
        f.write(md_text)

    print("\n" + md_text, flush=True)
    return 0 if passed_count == total_count else 1


if __name__ == "__main__":
    raise SystemExit(main())
