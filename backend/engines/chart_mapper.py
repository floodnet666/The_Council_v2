import re
from typing import Any, Dict, Optional
import polars as pl

from schemas.query_plan import QueryPlan


_NUMERIC_DTYPES = (
    pl.Int8, pl.Int16, pl.Int32, pl.Int64,
    pl.UInt8, pl.UInt16, pl.UInt32, pl.UInt64,
    pl.Float32, pl.Float64,
)
_DATE_DTYPES = (pl.Date, pl.Datetime)
_ISO_TEMPORAL_RE = re.compile(r"^\d{4}-\d{2}(?:-\d{2})?(?:[T ]\d{2}:\d{2}:\d{2})?$")

_CHART_KEYWORD_RULES = [
    ("horizontal_bar", re.compile(r"\b(?:barras?\s+horizont\w*|horizontal\s+bar|barh)\b", re.IGNORECASE)),
    ("stacked_bar", re.compile(r"\b(?:barras?\s+empilhad\w*|stacked\s+bar|empilhad\w*)\b", re.IGNORECASE)),
    ("grouped_bar", re.compile(r"\b(?:barras?\s+agrupad\w*|grouped\s+bar|agrupad\w*|lado\s+a\s+lado)\b", re.IGNORECASE)),
    ("heatmap", re.compile(r"\b(?:heatmap|heat\s+map|mapa\s+de\s+calor|matriz\s+de\s+calor)\b", re.IGNORECASE)),
    ("box", re.compile(r"\b(?:boxplot|box\s*plot|diagrama\s+de\s+caixa|gr[aá]fico\s+de\s+caixa)\b", re.IGNORECASE)),
    ("histogram", re.compile(r"\b(?:histograma?|histograms?)\b", re.IGNORECASE)),
    ("donut", re.compile(r"\b(?:donut|doughnut|rosca|anel)\b", re.IGNORECASE)),
    ("pie", re.compile(r"\b(?:pizza|pie|propor[cç][aã]o|propor[cç][oõ]es)\b", re.IGNORECASE)),
    ("area", re.compile(r"\b(?:gr[aá]fico\s+de\s+[aá]rea|area\s+chart|\b[aá]rea\b)\b", re.IGNORECASE)),
    ("scatter", re.compile(r"\b(?:dispers[aã]o|scatter|nuvem\s+de\s+pontos)\b", re.IGNORECASE)),
    ("line", re.compile(r"\b(?:linhas?|line\s+chart|evolu[cç][aã]o|ao\s+longo|tend[eê]ncia|s[eé]rie\s+temporal)\b", re.IGNORECASE)),
    ("bar", re.compile(r"\b(?:barras?|bar\s+chart|colunas?)\b", re.IGNORECASE)),
]


def _detect_requested_chart_type(user_query: str) -> Optional[str]:
    q = user_query or ""
    for ctype, pat in _CHART_KEYWORD_RULES:
        if pat.search(q):
            return ctype
    return None


def _is_temporal_column(df: pl.DataFrame, col: str) -> bool:
    dtype = df.schema.get(col)
    if dtype in _DATE_DTYPES:
        return True
    if any(tok in col.lower() for tok in ("date", "data", "mes", "month", "year_month", "ym", "ano", "year", "dia")):
        return True
    if dtype in (pl.Utf8, pl.String, pl.Categorical):
        sample = df[col].drop_nulls().head(10).to_list()
        if sample and all(isinstance(v, str) and bool(_ISO_TEMPORAL_RE.match(v.strip())) for v in sample):
            return True
    return False


def sort_dataframe_for_chart(result_df: pl.DataFrame, chart_cfg: Optional[Dict[str, Any]]) -> pl.DataFrame:
    """Ensure chronological ascending ordering for temporal line/area charts."""
    if not chart_cfg or result_df.height == 0:
        return result_df
    ctype = chart_cfg.get("chart_type")
    x_col = chart_cfg.get("x_axis")
    if ctype in ("line", "area") and chart_cfg.get("x_scale") == "date" and x_col in result_df.columns:
        color_col = chart_cfg.get("color_by")
        sort_cols = [color_col, x_col] if (color_col and color_col in result_df.columns) else [x_col]
        return result_df.sort(sort_cols)
    return result_df


def map_plan_to_chart_schema(
    plan: Optional[QueryPlan],
    result_df: pl.DataFrame,
    user_query: str = "",
) -> Optional[Dict[str, Any]]:
    """
    Deterministic Grammar-of-Graphics mapper from (QueryPlan, Polars DataFrame)
    to ChartSchema across 12 chart types, guaranteeing every referenced column
    exists in result_df.columns along with accurate scale/axis metadata.
    """
    if result_df.height == 0 or len(result_df.columns) == 0:
        return None

    schema = result_df.schema
    cols = result_df.columns
    numeric_cols = [c for c, t in schema.items() if t in _NUMERIC_DTYPES]
    non_numeric_cols = [c for c in cols if c not in numeric_cols]
    date_cols = [c for c in non_numeric_cols if _is_temporal_column(result_df, c)]

    if not numeric_cols:
        return None

    requested_type = _detect_requested_chart_type(user_query)
    plan_override = plan.chart_override if (plan and plan.chart_override) else None

    # Honor specific user intent if LLM defaulted to generic "bar" or omitted chart_override
    if requested_type and (plan_override is None or (plan_override == "bar" and requested_type != "bar")):
        chart_type: Optional[str] = requested_type
    else:
        chart_type = plan_override or requested_type

    # Automatic fallback selection from DataFrame shape
    if chart_type is None:
        if len(cols) == 1 and len(numeric_cols) == 1:
            chart_type = "histogram"
        elif len(non_numeric_cols) == 0 and len(numeric_cols) >= 2:
            chart_type = "scatter"
        elif date_cols:
            chart_type = "line"
        elif len(non_numeric_cols) >= 2 and len(numeric_cols) >= 1:
            chart_type = "grouped_bar"
        elif result_df.height <= 6 and any(w in (user_query or "").lower() for w in ("share", "participa", "%")):
            chart_type = "pie"
        else:
            chart_type = "bar"

    # Shape-specific mapping & guardrails
    if chart_type == "histogram":
        x_axis = numeric_cols[0]
        return {
            "chart_type": "histogram",
            "x_axis": x_axis,
            "y_axis": None,
            "color_by": non_numeric_cols[0] if non_numeric_cols else None,
            "z_axis": None,
            "orientation": None,
            "barmode": None,
            "x_scale": "linear",
            "y_scale": "linear",
            "title": f"Distribuição de {x_axis}",
        }

    if chart_type == "scatter":
        if len(numeric_cols) < 2:
            return None
        x_axis, y_axis = numeric_cols[0], numeric_cols[1]
        color_by = non_numeric_cols[0] if non_numeric_cols else None
        return {
            "chart_type": "scatter",
            "x_axis": x_axis,
            "y_axis": y_axis,
            "color_by": color_by,
            "z_axis": None,
            "orientation": None,
            "barmode": None,
            "x_scale": "linear",
            "y_scale": "linear",
            "title": f"{y_axis} vs {x_axis}",
        }

    if chart_type == "box":
        y_axis = numeric_cols[0]
        x_axis = non_numeric_cols[0] if non_numeric_cols else y_axis
        x_scale = "category" if non_numeric_cols else "linear"
        return {
            "chart_type": "box",
            "x_axis": x_axis,
            "y_axis": y_axis,
            "color_by": None,
            "z_axis": None,
            "orientation": None,
            "barmode": None,
            "x_scale": x_scale,
            "y_scale": "linear",
            "title": f"Distribuição de {y_axis} por {x_axis}" if non_numeric_cols else f"Distribuição de {y_axis}",
        }

    if chart_type == "heatmap":
        if len(non_numeric_cols) >= 2:
            x_axis, y_axis = non_numeric_cols[0], non_numeric_cols[1]
            z_axis = numeric_cols[0]
            return {
                "chart_type": "heatmap",
                "x_axis": x_axis,
                "y_axis": y_axis,
                "color_by": None,
                "z_axis": z_axis,
                "orientation": None,
                "barmode": None,
                "x_scale": "date" if x_axis in date_cols else "category",
                "y_scale": "date" if y_axis in date_cols else "category",
                "title": f"{z_axis} por {x_axis} e {y_axis}",
            }
        # Fallback if only 1 categorical dimension exists
        chart_type = "bar"

    if chart_type in ("grouped_bar", "stacked_bar"):
        if len(non_numeric_cols) >= 2:
            x_axis = date_cols[0] if date_cols else non_numeric_cols[0]
            other_cats = [c for c in non_numeric_cols if c != x_axis]
            color_by = other_cats[0]
            y_axis = numeric_cols[0]
            barmode = "group" if chart_type == "grouped_bar" else "stack"
            return {
                "chart_type": chart_type,
                "x_axis": x_axis,
                "y_axis": y_axis,
                "color_by": color_by,
                "z_axis": None,
                "orientation": "v",
                "barmode": barmode,
                "x_scale": "date" if x_axis in date_cols else "category",
                "y_scale": "linear",
                "title": f"{y_axis} por {x_axis} ({color_by})",
            }
        chart_type = "bar"

    if len(cols) < 2:
        return None

    # Standard 2-axis charts: bar, horizontal_bar, line, area, pie, donut
    if non_numeric_cols:
        x_axis = date_cols[0] if date_cols else non_numeric_cols[0]
        y_axis = numeric_cols[0]
        other_cats = [c for c in non_numeric_cols if c != x_axis]
        color_by = other_cats[0] if (other_cats and chart_type in ("line", "area")) else None
    elif len(numeric_cols) >= 2:
        x_axis = numeric_cols[0]
        y_axis = numeric_cols[1]
        color_by = None
    else:
        return None

    # Pie / Donut require strictly positive numeric values; fallback to bar if negatives present
    if chart_type in ("pie", "donut"):
        min_val = result_df[y_axis].drop_nulls().min()
        if min_val is None or float(min_val) <= 0.0:
            chart_type = "bar"

    if chart_type == "horizontal_bar":
        return {
            "chart_type": "horizontal_bar",
            "x_axis": x_axis,
            "y_axis": y_axis,
            "color_by": None,
            "z_axis": None,
            "orientation": "h",
            "barmode": None,
            "x_scale": "linear",
            "y_scale": "date" if x_axis in date_cols else "category",
            "title": f"{y_axis} por {x_axis}",
        }

    x_is_date = x_axis in date_cols
    x_scale = "date" if x_is_date else ("linear" if x_axis in numeric_cols else "category")
    orientation = "v" if chart_type == "bar" else None

    return {
        "chart_type": chart_type,
        "x_axis": x_axis,
        "y_axis": y_axis,
        "color_by": color_by,
        "z_axis": None,
        "orientation": orientation,
        "barmode": None,
        "x_scale": x_scale,
        "y_scale": "linear",
        "title": f"{y_axis} por {x_axis}",
    }
