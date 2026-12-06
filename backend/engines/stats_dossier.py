import math
from typing import Any, Dict, Optional
import numpy as np
import polars as pl

from schemas.query_plan import QueryPlan
from utils.json_utils import sanitize_for_json


_NUMERIC_DTYPES = (
    pl.Int8, pl.Int16, pl.Int32, pl.Int64,
    pl.UInt8, pl.UInt16, pl.UInt32, pl.UInt64,
    pl.Float32, pl.Float64,
)
_DATE_DTYPES = (pl.Date, pl.Datetime)


def compute_statistical_dossier(result_df: pl.DataFrame, plan: Optional[QueryPlan] = None) -> Dict[str, Any]:
    """
    Deterministically compute univariate, concentration, temporal trend, and
    bivariate correlation statistics directly from executed Polars results.
    """
    n_rows = result_df.height
    schema = result_df.schema
    numeric_cols = [c for c, t in schema.items() if t in _NUMERIC_DTYPES]
    dim_cols = [c for c in result_df.columns if c not in numeric_cols]
    key_col = dim_cols[0] if dim_cols else None
    truncated_by_limit = bool(plan and plan.limit and n_rows >= plan.limit)

    metrics: Dict[str, Dict[str, Any]] = {}
    for col in numeric_cols[:6]:
        s = result_df[col].drop_nulls()
        if s.len() == 0:
            metrics[col] = {"count": 0, "null_count": int(result_df[col].null_count())}
            continue
        arr = s.to_numpy().astype(float)
        stat_entry: Dict[str, Any] = {
            "count": int(s.len()),
            "null_count": int(result_df[col].null_count()),
            "sum": float(np.sum(arr)),
            "mean": float(np.mean(arr)),
            "median": float(np.median(arr)),
            "std": float(np.std(arr, ddof=1)) if len(arr) > 1 else 0.0,
            "min": float(np.min(arr)),
            "max": float(np.max(arr)),
        }
        if key_col and n_rows > 1:
            non_null_df = result_df.filter(pl.col(col).is_not_null())
            if non_null_df.height > 0:
                max_idx = int(non_null_df[col].arg_max())
                min_idx = int(non_null_df[col].arg_min())
                stat_entry["max_key"] = non_null_df[key_col][max_idx]
                stat_entry["min_key"] = non_null_df[key_col][min_idx]
                if not truncated_by_limit:
                    total_abs = float(np.sum(np.abs(arr)))
                    if total_abs > 0 and float(np.min(arr)) >= 0:
                        sorted_desc = np.sort(arr)[::-1]
                        stat_entry["top1_share_pct"] = round(float(sorted_desc[0] / total_abs * 100.0), 2)
                        stat_entry["top3_share_pct"] = round(float(np.sum(sorted_desc[:3]) / total_abs * 100.0), 2)
        metrics[col] = stat_entry

    dossier: Dict[str, Any] = {
        "row_count": n_rows,
        "columns": result_df.columns,
        "metrics": metrics,
        "truncated_by_limit": truncated_by_limit,
    }
    if truncated_by_limit and plan is not None:
        dossier["scope_note"] = (
            f"Truncated to top {plan.limit} rows; metrics reflect ONLY these {n_rows} returned rows, "
            "NOT the total dataset or entire period."
        )

    # Temporal trend analysis if first dimension looks temporal or Date/Datetime
    is_temporal = bool(
        key_col
        and (
            schema[key_col] in _DATE_DTYPES
            or any(tok in key_col.lower() for tok in ("date", "data", "mes", "month", "ano", "year", "week", "dia"))
        )
    )
    if is_temporal and numeric_cols and n_rows >= 3:
        y_col = numeric_cols[0]
        ordered = result_df.sort(key_col)
        y_vals = ordered[y_col].to_numpy().astype(float)
        mask = ~np.isnan(y_vals)
        y_clean = y_vals[mask]
        if len(y_clean) >= 3:
            x = np.arange(len(y_clean), dtype=float)
            slope, intercept = np.polyfit(x, y_clean, 1)
            y_pred = slope * x + intercept
            ss_res = float(np.sum((y_clean - y_pred) ** 2))
            ss_tot = float(np.sum((y_clean - np.mean(y_clean)) ** 2))
            r2 = 1.0 - (ss_res / ss_tot) if ss_tot > 0 else 0.0
            first_v, last_v = float(y_clean[0]), float(y_clean[-1])
            pct_change = ((last_v - first_v) / abs(first_v) * 100.0) if first_v != 0 else None
            dossier["trend"] = {
                "axis": key_col,
                "metric": y_col,
                "ols_slope": round(float(slope), 6),
                "r2": round(float(r2), 4),
                "pct_change_first_to_last": round(pct_change, 2) if pct_change is not None else None,
            }

    # Bivariate correlation when >= 2 numeric columns and >= 3 rows
    if len(numeric_cols) >= 2 and n_rows >= 3:
        c1, c2 = numeric_cols[0], numeric_cols[1]
        pair_df = result_df.select([c1, c2]).drop_nulls()
        if pair_df.height >= 3:
            a = pair_df[c1].to_numpy().astype(float)
            b = pair_df[c2].to_numpy().astype(float)
            if np.std(a) > 0 and np.std(b) > 0:
                r = float(np.corrcoef(a, b)[0, 1])
                if not math.isnan(r):
                    dossier["correlation"] = {
                        "col_a": c1,
                        "col_b": c2,
                        "pearson_r": round(r, 4),
                        "n": int(pair_df.height),
                        "spurious_risk": pair_df.height < 30,
                    }

    return sanitize_for_json(dossier)
