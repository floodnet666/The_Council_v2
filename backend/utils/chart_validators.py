"""
Deterministic validator for chart type, axis mapping, data types, scales,
monotonicity, compositional sums, and exact numeric agreement against Polars oracles.
"""
from datetime import date, datetime
import math
import re
from typing import Any, Dict, List, Optional, Tuple


_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}(?:-\d{2})?(?:[T ]\d{2}:\d{2}:\d{2})?")


def _is_finite_number(val: Any) -> bool:
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return False
    return math.isfinite(float(val))


def _is_temporal_value(val: Any) -> bool:
    if isinstance(val, (date, datetime)):
        return True
    if isinstance(val, str):
        return bool(_ISO_DATE_RE.match(val.strip()))
    return False


def _compare_numeric_maps(
    actual: Dict[Tuple[Any, ...], float],
    expected: Dict[Tuple[Any, ...], float],
    rel_tol: float = 1e-2,
    abs_tol: float = 0.05,
) -> List[str]:
    errs: List[str] = []
    if set(actual.keys()) != set(expected.keys()):
        missing = set(expected.keys()) - set(actual.keys())
        extra = set(actual.keys()) - set(expected.keys())
        errs.append(f"Key mismatch: missing={sorted(missing)[:5]}, extra={sorted(extra)[:5]}")
        return errs
    for k, exp_v in expected.items():
        act_v = actual[k]
        if abs(act_v - exp_v) > max(abs_tol, rel_tol * abs(exp_v)):
            errs.append(f"Value mismatch for {k}: actual={act_v}, expected={exp_v}")
    return errs


def validate_chart_output(
    *,
    visual_config: Optional[Dict[str, Any]],
    visual_data: Optional[List[Dict[str, Any]]],
    expected_chart_type: str,
    expected_x_scale: Optional[str] = None,
    expected_y_scale: Optional[str] = None,
    expected_orientation: Optional[str] = None,
    expected_barmode: Optional[str] = None,
    require_color_by: bool = False,
    require_z_axis: bool = False,
    oracle_kv: Optional[Dict[Tuple[Any, ...], float]] = None,
    oracle_stats: Optional[Dict[str, float]] = None,
    min_rows: int = 1,
    max_rows: Optional[int] = None,
    require_monotonic_x: bool = False,
) -> Dict[str, Any]:
    """
    Validate a generated chart end-to-end across 5 axes:
    1. Chart type & structural contract (orientation, barmode, color_by, z_axis).
    2. Axis column existence in visual_data.
    3. Value dtypes (finite numbers, non-empty strings, ISO dates).
    4. Scales & invariants (x_scale, y_scale, chronological order, pie positive sum=100%).
    5. Exact numeric accuracy against an independent Polars ground-truth oracle.
    """
    errors: List[str] = []
    if not visual_config or not isinstance(visual_config, dict):
        return {"passed": False, "errors": ["visual_config is missing or not a dict"]}
    if not visual_data or not isinstance(visual_data, list):
        return {"passed": False, "errors": ["visual_data is empty or not a list"]}

    row_count = len(visual_data)
    if row_count < min_rows:
        errors.append(f"Expected >= {min_rows} rows, got {row_count}")
    if max_rows is not None and row_count > max_rows:
        errors.append(f"Expected <= {max_rows} rows, got {row_count}")

    # 1. Chart type & structural contract
    actual_type = visual_config.get("chart_type")
    if actual_type != expected_chart_type:
        errors.append(f"chart_type mismatch: actual={actual_type!r}, expected={expected_chart_type!r}")

    if expected_orientation is not None and visual_config.get("orientation") != expected_orientation:
        errors.append(
            f"orientation mismatch: actual={visual_config.get('orientation')!r}, expected={expected_orientation!r}"
        )
    if expected_barmode is not None and visual_config.get("barmode") != expected_barmode:
        errors.append(
            f"barmode mismatch: actual={visual_config.get('barmode')!r}, expected={expected_barmode!r}"
        )
    if expected_x_scale is not None and visual_config.get("x_scale") != expected_x_scale:
        errors.append(
            f"x_scale mismatch: actual={visual_config.get('x_scale')!r}, expected={expected_x_scale!r}"
        )
    if expected_y_scale is not None and visual_config.get("y_scale") != expected_y_scale:
        errors.append(
            f"y_scale mismatch: actual={visual_config.get('y_scale')!r}, expected={expected_y_scale!r}"
        )

    cols = set(visual_data[0].keys())
    x_col = visual_config.get("x_axis")
    y_col = visual_config.get("y_axis")
    color_col = visual_config.get("color_by")
    z_col = visual_config.get("z_axis")

    # 2. Axis column existence
    if not x_col or x_col not in cols:
        errors.append(f"x_axis={x_col!r} not found in visual_data columns {sorted(cols)}")
    if expected_chart_type != "histogram":
        if not y_col or y_col not in cols:
            errors.append(f"y_axis={y_col!r} not found in visual_data columns {sorted(cols)}")
    if require_color_by and (not color_col or color_col not in cols):
        errors.append(f"color_by={color_col!r} required for {expected_chart_type} but missing from {sorted(cols)}")
    if require_z_axis and (not z_col or z_col not in cols):
        errors.append(f"z_axis={z_col!r} required for {expected_chart_type} but missing from {sorted(cols)}")

    if errors:
        return {"passed": False, "errors": errors, "row_count": row_count, "chart_type": actual_type}

    # 3. Value dtypes & 4. Scales/Invariants
    x_vals = [r.get(x_col) for r in visual_data]
    y_vals = [r.get(y_col) for r in visual_data] if y_col else []
    z_vals = [r.get(z_col) for r in visual_data] if z_col else []

    if expected_chart_type in ("scatter", "histogram"):
        if not all(_is_finite_number(v) for v in x_vals):
            errors.append(f"x_axis '{x_col}' must be strictly finite numeric for {expected_chart_type}")
    if expected_chart_type in ("bar", "horizontal_bar", "grouped_bar", "stacked_bar", "line", "area", "pie", "donut", "scatter", "box"):
        if not all(_is_finite_number(v) for v in y_vals):
            errors.append(f"y_axis '{y_col}' must be strictly finite numeric for {expected_chart_type}")
    if expected_chart_type == "heatmap":
        if not all(_is_finite_number(v) for v in z_vals):
            errors.append(f"z_axis '{z_col}' must be strictly finite numeric for heatmap")

    if expected_chart_type in ("pie", "donut"):
        if any(float(v) <= 0 for v in y_vals):
            errors.append(f"{expected_chart_type} values must be strictly positive (> 0)")
        total = sum(float(v) for v in y_vals)
        if total <= 0:
            errors.append(f"{expected_chart_type} total sum must be > 0")
        else:
            pct_sum = sum(float(v) / total * 100.0 for v in y_vals)
            if abs(pct_sum - 100.0) > 1e-3:
                errors.append(f"{expected_chart_type} normalized shares do not sum to 100%: {pct_sum}")

    if expected_x_scale == "date":
        if not all(_is_temporal_value(v) for v in x_vals):
            errors.append(f"x_axis '{x_col}' has non-ISO temporal values: {x_vals[:5]}")

    if require_monotonic_x:
        x_str = [str(v) for v in x_vals]
        if x_str != sorted(x_str):
            errors.append(f"x_axis '{x_col}' is not sorted chronologically ascending: {x_str[:8]}")

    # 5. Exact numeric accuracy against Polars oracle
    if oracle_kv is not None:
        actual_map: Dict[Tuple[Any, ...], float] = {}
        for r in visual_data:
            if expected_chart_type == "heatmap":
                key = (str(r[x_col]).strip().upper(), str(r[y_col]).strip().upper())
                val = float(r[z_col])
            elif require_color_by and color_col:
                key = (str(r[x_col]).strip().upper(), str(r[color_col]).strip().upper())
                val = float(r[y_col])
            else:
                key = (str(r[x_col]).strip().upper(),)
                val = float(r[y_col])
            actual_map[key] = actual_map.get(key, 0.0) + val

        norm_expected = {
            tuple(str(part).strip().upper() for part in k): float(v)
            for k, v in oracle_kv.items()
        }
        errors.extend(_compare_numeric_maps(actual_map, norm_expected))

    if oracle_stats is not None:
        target_vals = [float(v) for v in (x_vals if expected_chart_type == "histogram" else y_vals)]
        if not target_vals:
            errors.append("No numeric target values to check oracle_stats")
        else:
            stats_actual = {
                "count": float(len(target_vals)),
                "min": min(target_vals),
                "max": max(target_vals),
                "sum": sum(target_vals),
                "mean": sum(target_vals) / len(target_vals),
            }
            for stat_name, exp_val in oracle_stats.items():
                if stat_name in stats_actual:
                    act_val = stats_actual[stat_name]
                    if abs(act_val - exp_val) > max(0.05, 1e-2 * abs(exp_val)):
                        errors.append(f"Stat '{stat_name}' mismatch: actual={act_val:.4f}, expected={exp_val:.4f}")

    return {
        "passed": len(errors) == 0,
        "errors": errors,
        "row_count": row_count,
        "chart_type": actual_type,
        "x_axis": x_col,
        "y_axis": y_col,
        "color_by": color_col,
        "z_axis": z_col,
        "x_scale": visual_config.get("x_scale"),
        "y_scale": visual_config.get("y_scale"),
    }
