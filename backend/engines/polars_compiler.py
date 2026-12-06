from datetime import datetime
from difflib import get_close_matches
from typing import Any, Dict, List, Optional, Tuple
import polars as pl

from schemas.query_plan import AggregationSpec, CompositeQueryPlan, DerivedColumnSpec, FilterSpec, QueryPlan
from utils.json_utils import sanitize_for_json
from utils.logging_config import logger


_NUMERIC_DTYPES = (
    pl.Int8, pl.Int16, pl.Int32, pl.Int64,
    pl.UInt8, pl.UInt16, pl.UInt32, pl.UInt64,
    pl.Float32, pl.Float64,
)
_DATE_DTYPES = (pl.Date, pl.Datetime)

_DIACRITIC_MAP: Dict[str, str] = {
    "Á": "A", "À": "A", "Â": "A", "Ã": "A", "Ä": "A", "Å": "A",
    "É": "E", "È": "E", "Ê": "E", "Ë": "E",
    "Í": "I", "Ì": "I", "Î": "I", "Ï": "I",
    "Ó": "O", "Ò": "O", "Ô": "O", "Õ": "O", "Ö": "O",
    "Ú": "U", "Ù": "U", "Û": "U", "Ü": "U",
    "Ç": "C", "Ñ": "N",
}


def _canonical_text_expr(col_expr: pl.Expr) -> pl.Expr:
    """Normalize whitespace, case, and Latin diacritics natively in Polars streaming engine."""
    expr = col_expr.cast(pl.String).str.strip_chars().str.replace_all(r"\s+", " ").str.to_uppercase()
    return expr.str.replace_many(_DIACRITIC_MAP)


def _canonical_py_str(val: Any) -> str:
    s = " ".join(str(val or "").strip().upper().split())
    return "".join(_DIACRITIC_MAP.get(ch, ch) for ch in s)


def _coerce_scalar_for_dtype(value: Any, dtype: Optional[pl.DataType]) -> Any:
    if value is None or dtype is None:
        return value
    if dtype in _DATE_DTYPES and isinstance(value, str):
        s = value.strip()
        for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%Y-%m-%d %H:%M:%S"):
            try:
                parsed = datetime.strptime(s, fmt)
                return parsed.date() if dtype == pl.Date else parsed
            except ValueError:
                continue
        return value
    if dtype == pl.Boolean and isinstance(value, str):
        low = value.strip().lower()
        if low in ("true", "t", "1", "yes"):
            return True
        if low in ("false", "f", "0", "no"):
            return False
    if dtype in (pl.Float32, pl.Float64) and isinstance(value, str):
        try:
            return float(value.replace(",", ""))
        except ValueError:
            return value
    if dtype in (pl.Int8, pl.Int16, pl.Int32, pl.Int64, pl.UInt8, pl.UInt16, pl.UInt32, pl.UInt64) and isinstance(value, str):
        try:
            return int(float(value.replace(",", "")))
        except ValueError:
            return value
    return value


class PolarsCompiler:
    """
    Stage A static semantic validator + pure Polars LazyFrame compiler +
    Stage B predicate-relaxation diagnostic for 0-row queries.
    """

    def __init__(
        self,
        df: pl.LazyFrame,
        schema_partition: Optional[Dict[str, Any]] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ):
        self.df = df
        self.schema_partition = schema_partition or {}
        self.metadata = metadata or {}

    def validate_plan(self, plan: QueryPlan) -> Optional[str]:
        """Stage A: Enforce cross-field semantic and type invariants before Polars execution."""
        schema = self.df.collect_schema()
        available_types: Dict[str, Any] = {name: dtype for name, dtype in schema.items()}
        id_cols = set(self.schema_partition.get("id_cols", []))
        if not id_cols:
            id_cols = {
                col for col, st in self.metadata.get("semantic_types", {}).items() if st == "ID"
            }

        for d in plan.derived_columns:
            if d.left not in available_types:
                return f"Unknown column '{d.left}' in derived_columns['{d.name}']. Available: {list(available_types.keys())}"
            if d.op in ("add", "sub", "mul", "div"):
                if d.right is not None:
                    if d.right not in available_types:
                        return f"Unknown right column '{d.right}' in derived_columns['{d.name}']."
                elif d.literal_value is None:
                    return f"Binary op '{d.op}' in derived_columns['{d.name}'] requires 'right' or 'literal_value'."
                available_types[d.name] = pl.Float64
            elif d.op == "abs":
                available_types[d.name] = pl.Float64
            elif d.op == "date_diff_days":
                if not d.right or d.right not in available_types:
                    return f"date_diff_days in '{d.name}' requires valid 'right' date column."
                if available_types[d.left] not in _DATE_DTYPES or available_types[d.right] not in _DATE_DTYPES:
                    return f"date_diff_days requires Date/Datetime columns, got '{d.left}'={available_types[d.left]}, '{d.right}'={available_types[d.right]}."
                available_types[d.name] = pl.Float64
            elif d.op == "date_part":
                if available_types[d.left] not in _DATE_DTYPES:
                    return f"date_part requires Date/Datetime column, got '{d.left}'={available_types[d.left]}."
                part = d.part or "year_month"
                available_types[d.name] = pl.Int32 if part in ("year", "month", "weekday") else pl.String

        for f in plan.filters:
            if f.column not in available_types:
                return f"Unknown filter column '{f.column}'. Available: {list(available_types.keys())}"
            if f.op in ("last_n_months", "last_n_days"):
                col_dtype = available_types.get(f.column)
                if col_dtype not in _DATE_DTYPES:
                    return f"Filter op '{f.op}' requires Date/Datetime column, got '{f.column}' ({col_dtype})."
                if f.value is None or isinstance(f.value, bool):
                    return f"Filter op '{f.op}' on '{f.column}' requires integer 'value' >= 1."
                try:
                    n_val = int(f.value)
                except (TypeError, ValueError):
                    return f"Filter op '{f.op}' on '{f.column}' requires integer 'value' >= 1, got {f.value!r}."
                if n_val < 1:
                    return f"Filter op '{f.op}' on '{f.column}' requires 'value' >= 1, got {n_val}."
                continue
            if f.op in ("eq", "neq", "gt", "gte", "lt", "lte", "contains_ci") and f.value is None:
                return f"Filter op '{f.op}' on '{f.column}' requires 'value'."
            if f.op == "in" and not f.values:
                return f"Filter op 'in' on '{f.column}' requires non-empty 'values'."

        for g in plan.group_by:
            if g not in available_types:
                return f"Unknown group_by column '{g}'. Available: {list(available_types.keys())}"

        agg_aliases: set[str] = set()
        for agg in plan.aggregations:
            if agg.op != "count" and agg.column not in available_types:
                return f"Unknown aggregation column '{agg.column}'. Available: {list(available_types.keys())}"
            if agg.op == "count" and agg.column != "*" and agg.column not in available_types:
                return f"Unknown count column '{agg.column}'."
            if agg.op in ("sum", "mean", "median", "std", "quantile", "corr"):
                if agg.column in id_cols:
                    return f"Semantic error: Cannot run '{agg.op}' on ID column '{agg.column}'."
                col_dtype = available_types.get(agg.column)
                if col_dtype not in _NUMERIC_DTYPES:
                    return f"Type error: '{agg.op}' requires numeric column, got '{agg.column}' ({col_dtype})."
            if agg.op == "corr":
                if not agg.column_b or agg.column_b not in available_types:
                    return "Aggregation 'corr' requires valid 'column_b'."
                if available_types[agg.column_b] not in _NUMERIC_DTYPES:
                    return f"Type error: 'corr' column_b '{agg.column_b}' must be numeric."
            if agg.op == "quantile" and agg.q is None:
                return "Aggregation 'quantile' requires 'q' in [0.0, 1.0]."
            agg_aliases.add(agg.alias)

        valid_post_cols = set(plan.group_by) | agg_aliases if plan.aggregations else set(available_types.keys())
        for h in plan.having:
            if h.column not in valid_post_cols:
                return f"Unknown HAVING column/alias '{h.column}'. Available: {sorted(valid_post_cols)}"

        for sc in plan.select_columns:
            if sc not in available_types and sc not in agg_aliases:
                return f"Unknown select column '{sc}'."

        for sb in plan.sort_by:
            if sb.column not in valid_post_cols:
                return f"Unknown sort_by column '{sb.column}'. Available: {sorted(valid_post_cols)}"

        return None

    def _compile_derived(self, d: DerivedColumnSpec) -> pl.Expr:
        left = pl.col(d.left)
        if d.op == "abs":
            return left.cast(pl.Float64, strict=False).abs().alias(d.name)
        if d.op in ("add", "sub", "mul", "div"):
            right = (
                pl.col(d.right).cast(pl.Float64, strict=False)
                if d.right is not None
                else pl.lit(float(d.literal_value))
            )
            l_num = left.cast(pl.Float64, strict=False)
            if d.op == "add":
                return (l_num + right).alias(d.name)
            if d.op == "sub":
                return (l_num - right).alias(d.name)
            if d.op == "mul":
                return (l_num * right).alias(d.name)
            # Safe division guard: 0 denominator -> null
            return pl.when(right != 0).then(l_num / right).otherwise(None).alias(d.name)
        if d.op == "date_diff_days":
            return (left - pl.col(d.right)).dt.total_days().cast(pl.Float64).alias(d.name)
        if d.op == "date_part":
            part = d.part or "year_month"
            if part == "year":
                return left.dt.year().alias(d.name)
            if part == "month":
                return left.dt.month().alias(d.name)
            if part == "weekday":
                return left.dt.weekday().alias(d.name)
            if part == "month_name":
                return left.dt.strftime("%B").alias(d.name)
            return left.dt.strftime("%Y-%m").alias(d.name)
        raise ValueError(f"Unsupported derived op: {d.op}")

    def _compile_filter(
        self,
        f: FilterSpec,
        schema: Dict[str, Any],
        relative_cutoffs: Optional[Dict[Tuple[str, str, int], Any]] = None,
    ) -> pl.Expr:
        col = pl.col(f.column)
        dtype = schema.get(f.column)
        if f.op in ("last_n_months", "last_n_days"):
            n_val = int(f.value)
            key = (f.column, f.op, n_val)
            if relative_cutoffs is not None:
                cutoff = relative_cutoffs.get(key)
                if cutoff is None:
                    return pl.lit(False)
                return col >= pl.lit(cutoff)
            offset = f"-{n_val}mo" if f.op == "last_n_months" else f"-{n_val}d"
            return col >= col.max().dt.offset_by(offset)
        if f.op == "is_null":
            return col.is_null()
        if f.op == "is_not_null":
            return col.is_not_null()
        if f.op == "contains_ci":
            return _canonical_text_expr(col).str.contains(_canonical_py_str(f.value), literal=True)
        if f.op == "in":
            coerced = [_coerce_scalar_for_dtype(v, dtype) for v in (f.values or [])]
            if dtype in (pl.String, pl.Utf8, pl.Categorical):
                normed = [_canonical_py_str(v) for v in coerced]
                return _canonical_text_expr(col).is_in(normed)
            return col.is_in(coerced)

        val = _coerce_scalar_for_dtype(f.value, dtype)
        if f.op == "eq":
            if dtype in (pl.String, pl.Utf8, pl.Categorical) and isinstance(val, str):
                return _canonical_text_expr(col) == _canonical_py_str(val)
            return col == pl.lit(val)
        if f.op == "neq":
            if dtype in (pl.String, pl.Utf8, pl.Categorical) and isinstance(val, str):
                return _canonical_text_expr(col) != _canonical_py_str(val)
            return col != pl.lit(val)
        if f.op == "gt":
            return col > pl.lit(val)
        if f.op == "gte":
            return col >= pl.lit(val)
        if f.op == "lt":
            return col < pl.lit(val)
        if f.op == "lte":
            return col <= pl.lit(val)
        raise ValueError(f"Unsupported filter op: {f.op}")

    def _compile_agg(self, agg: AggregationSpec) -> pl.Expr:
        if agg.op == "count":
            if agg.column == "*":
                return pl.len().alias(agg.alias)
            return pl.col(agg.column).count().alias(agg.alias)
        col = pl.col(agg.column)
        if agg.op == "sum":
            return col.sum().alias(agg.alias)
        if agg.op == "mean":
            return col.mean().alias(agg.alias)
        if agg.op == "median":
            return col.median().alias(agg.alias)
        if agg.op == "min":
            return col.min().alias(agg.alias)
        if agg.op == "max":
            return col.max().alias(agg.alias)
        if agg.op == "std":
            return col.std().alias(agg.alias)
        if agg.op == "n_unique":
            return col.n_unique().alias(agg.alias)
        if agg.op == "quantile":
            return col.quantile(float(agg.q)).alias(agg.alias)
        if agg.op == "corr":
            return pl.corr(agg.column, agg.column_b).alias(agg.alias)
        raise ValueError(f"Unsupported aggregation op: {agg.op}")

    def _diagnose_zero_rows(
        self,
        base_ldf: pl.LazyFrame,
        plan: QueryPlan,
        schema: Dict[str, Any],
        relative_cutoffs: Optional[Dict[Tuple[str, str, int], Any]] = None,
    ) -> Optional[Dict[str, Any]]:
        """Stage B: Test relaxing one filter at a time to surface literal typos and close matches."""
        if not plan.filters:
            return None
        for idx, suspect in enumerate(plan.filters):
            remaining = [f for j, f in enumerate(plan.filters) if j != idx]
            probe = base_ldf
            for rf in remaining:
                probe = probe.filter(self._compile_filter(rf, schema, relative_cutoffs))
            try:
                cnt = probe.select(pl.len()).collect(engine="streaming").item()
            except Exception:
                continue
            if cnt > 0 and suspect.op in ("eq", "contains_ci", "in"):
                suggestions: List[str] = []
                try:
                    uniques = (
                        probe.select(pl.col(suspect.column).cast(pl.String))
                        .drop_nulls()
                        .unique()
                        .limit(500)
                        .collect(engine="streaming")[suspect.column]
                        .to_list()
                    )
                    target = str(suspect.value if suspect.value is not None else (suspect.values[0] if suspect.values else ""))
                    suggestions = get_close_matches(target, uniques, n=5, cutoff=0.4) or uniques[:5]
                except Exception:
                    suggestions = []
                return {
                    "offending_filter": suspect.model_dump(),
                    "rows_without_filter": int(cnt),
                    "suggestions": suggestions,
                }
        return None

    def execute(self, plan: QueryPlan, extra_filters: Optional[List[pl.Expr]] = None) -> Dict[str, Any]:
        """Validate, compile, and execute a QueryPlan directly in Polars."""
        err = self.validate_plan(plan)
        if err:
            return {"error": err, "data": [], "columns": []}

        try:
            ldf = self.df
            for d in plan.derived_columns:
                ldf = ldf.with_columns(self._compile_derived(d))

            derived_schema = {k: v for k, v in ldf.collect_schema().items()}
            relative_cutoffs: Dict[Tuple[str, str, int], Any] = {}
            for f in plan.filters:
                if f.op in ("last_n_months", "last_n_days"):
                    n_val = int(f.value)
                    key = (f.column, f.op, n_val)
                    if key not in relative_cutoffs:
                        offset = f"-{n_val}mo" if f.op == "last_n_months" else f"-{n_val}d"
                        cutoff_df = ldf.select(pl.col(f.column).max().dt.offset_by(offset)).collect(engine="streaming")
                        relative_cutoffs[key] = cutoff_df[0, 0] if cutoff_df.height == 1 else None

            filtered_ldf = ldf
            for f in plan.filters:
                filtered_ldf = filtered_ldf.filter(self._compile_filter(f, derived_schema, relative_cutoffs))
            for ef in (extra_filters or []):
                filtered_ldf = filtered_ldf.filter(ef)

            if plan.group_by:
                agg_exprs = [self._compile_agg(a) for a in plan.aggregations] or [pl.len().alias("count")]
                str_group_cols = (
                    [g for g in plan.group_by if derived_schema.get(g) in (pl.String, pl.Utf8, pl.Categorical)]
                    if plan.normalize_case
                    else []
                )
                if str_group_cols:
                    group_keys: List[Any] = []
                    display_exprs: List[pl.Expr] = []
                    norm_aliases: List[str] = []
                    for g in plan.group_by:
                        if g in str_group_cols:
                            norm_name = f"__norm_{g}__"
                            group_keys.append(_canonical_text_expr(pl.col(g)).alias(norm_name))
                            clean_disp = pl.col(g).cast(pl.String).str.strip_chars().str.replace_all(r"\s+", " ")
                            display_exprs.append(clean_disp.drop_nulls().first().alias(g))
                            norm_aliases.append(norm_name)
                        else:
                            group_keys.append(g)
                    res_ldf = filtered_ldf.group_by(group_keys).agg(display_exprs + agg_exprs).drop(norm_aliases)
                else:
                    res_ldf = filtered_ldf.group_by(plan.group_by).agg(agg_exprs)
            elif plan.aggregations:
                agg_exprs = [self._compile_agg(a) for a in plan.aggregations]
                res_ldf = filtered_ldf.select(agg_exprs)
            else:
                res_ldf = filtered_ldf
                if plan.select_columns:
                    res_ldf = res_ldf.select(plan.select_columns)
                if plan.distinct:
                    res_ldf = res_ldf.unique(maintain_order=True)

            if plan.having:
                post_schema = {k: v for k, v in res_ldf.collect_schema().items()}
                for h in plan.having:
                    res_ldf = res_ldf.filter(self._compile_filter(h, post_schema))

            if plan.sort_by:
                res_ldf = res_ldf.sort(
                    [s.column for s in plan.sort_by],
                    descending=[s.descending for s in plan.sort_by],
                    nulls_last=True,
                )

            effective_limit = min(plan.limit or 5000, 5000)
            res_ldf = res_ldf.limit(effective_limit)
            result_df = res_ldf.collect(engine="streaming")

            zero_diag = None
            is_empty_agg = (
                not plan.group_by
                and result_df.height == 1
                and all(v in (0, None) for v in result_df.to_dicts()[0].values())
            )
            if (result_df.height == 0 or is_empty_agg) and plan.filters:
                zero_diag = self._diagnose_zero_rows(ldf, plan, derived_schema, relative_cutoffs)

            return {
                "error": None,
                "data": sanitize_for_json(result_df.to_dicts()),
                "columns": result_df.columns,
                "dataframe": result_df,
                "zero_row_diagnostic": zero_diag,
            }
        except Exception as exc:
            logger.error(f"[PolarsCompiler ERROR] {exc}")
            return {"error": str(exc), "data": [], "columns": []}

    def execute_composite(self, composite: CompositeQueryPlan) -> Dict[str, Any]:
        """Execute a multi-step CompositeQueryPlan and compute deterministic comparisons."""
        step_ids = [s.step_id for s in composite.steps]
        if len(step_ids) != len(set(step_ids)):
            return {"error": f"Duplicate step_id in CompositeQueryPlan: {step_ids}", "data": [], "columns": []}

        step_map = {s.step_id: s for s in composite.steps}
        for comp in composite.comparisons:
            if comp.left_step not in step_map:
                return {"error": f"Unknown comparison left_step '{comp.left_step}'. Available: {step_ids}", "data": [], "columns": []}
            if comp.right_step not in step_map:
                return {"error": f"Unknown comparison right_step '{comp.right_step}'. Available: {step_ids}", "data": [], "columns": []}

        schema = self.df.collect_schema()
        step_results: Dict[str, Dict[str, Any]] = {}
        for idx, step in enumerate(composite.steps):
            prior_ids = set(step_ids[:idx])
            extra_exprs: List[pl.Expr] = []
            for sf in getattr(step, "step_filters", []):
                if sf.source_step not in prior_ids:
                    return {
                        "error": f"Step '{step.step_id}' step_filter references unknown/non-prior source_step '{sf.source_step}'.",
                        "failed_step": step.step_id,
                        "data": [],
                        "columns": [],
                    }
                if sf.column not in schema.names():
                    return {
                        "error": f"Step '{step.step_id}' step_filter column '{sf.column}' not in schema.",
                        "failed_step": step.step_id,
                        "data": [],
                        "columns": [],
                    }
                src_rows = step_results[sf.source_step]["data"]
                if not src_rows:
                    extra_exprs.append(pl.lit(False))
                    continue
                if sf.source_column not in src_rows[0]:
                    return {
                        "error": f"Step '{step.step_id}' source_column '{sf.source_column}' missing in step '{sf.source_step}'.",
                        "failed_step": step.step_id,
                        "data": [],
                        "columns": [],
                    }
                vals = [r[sf.source_column] for r in src_rows if r.get(sf.source_column) is not None]
                if not vals:
                    extra_exprs.append(pl.lit(False))
                elif schema[sf.column] in (pl.String, pl.Utf8, pl.Categorical):
                    norm_vals = [_canonical_py_str(v) for v in vals]
                    extra_exprs.append(_canonical_text_expr(pl.col(sf.column)).is_in(norm_vals))
                else:
                    extra_exprs.append(pl.col(sf.column).is_in(vals))

            res = self.execute(step.plan, extra_filters=extra_exprs)
            if res.get("error"):
                return {
                    "error": f"Step '{step.step_id}' failed: {res['error']}",
                    "failed_step": step.step_id,
                    "data": [],
                    "columns": [],
                }
            step_results[step.step_id] = res

        comparisons_out: List[Dict[str, Any]] = []
        for comp in composite.comparisons:
            left_rows = step_results[comp.left_step]["data"]
            right_rows = step_results[comp.right_step]["data"]
            key = comp.key_column
            if left_rows and key not in left_rows[0]:
                return {"error": f"Comparison key '{key}' missing in step '{comp.left_step}'.", "data": [], "columns": []}
            if right_rows and key not in right_rows[0]:
                return {"error": f"Comparison key '{key}' missing in step '{comp.right_step}'.", "data": [], "columns": []}

            left_vals = [str(r.get(key)) for r in left_rows if r.get(key) is not None]
            right_vals = [str(r.get(key)) for r in right_rows if r.get(key) is not None]
            left_norm = [v.strip().lower() for v in left_vals]
            right_norm = [v.strip().lower() for v in right_vals]
            left_lookup = {v.strip().lower(): v for v in left_vals}
            right_lookup = {v.strip().lower(): v for v in right_vals}
            left_row_map = {
                str(r.get(key)).strip().lower(): {rk: rv for rk, rv in r.items() if rk != key}
                for r in left_rows
                if r.get(key) is not None
            }
            right_row_map = {
                str(r.get(key)).strip().lower(): {rk: rv for rk, rv in r.items() if rk != key}
                for r in right_rows
                if r.get(key) is not None
            }

            left_set = set(left_norm)
            right_set = set(right_norm)
            overlap_norm = [k for k in left_norm if k in right_set]
            only_left_norm = [k for k in left_norm if k not in right_set]
            only_right_norm = [k for k in right_norm if k not in left_set]

            comparisons_out.append(
                {
                    "left_step": comp.left_step,
                    "right_step": comp.right_step,
                    "key_column": key,
                    "left_items": left_vals,
                    "right_items": right_vals,
                    "exact_order_match": left_norm == right_norm,
                    "exact_set_match": left_set == right_set,
                    "overlap_count": len(overlap_norm),
                    "overlap_items": [left_lookup[k] for k in overlap_norm],
                    "overlap_details": [
                        {
                            key: left_lookup[k],
                            comp.left_step: left_row_map.get(k, {}),
                            comp.right_step: right_row_map.get(k, {}),
                        }
                        for k in overlap_norm
                    ],
                    "only_in_left": [left_lookup[k] for k in only_left_norm],
                    "only_in_right": [right_lookup[k] for k in only_right_norm],
                }
            )

        if len(composite.steps) == 1:
            only_res = step_results[composite.steps[0].step_id]
            return {
                "error": None,
                "data": only_res["data"],
                "columns": only_res["columns"],
                "dataframe": only_res["dataframe"],
                "zero_row_diagnostic": only_res.get("zero_row_diagnostic"),
                "step_results": step_results,
                "comparisons": comparisons_out,
            }

        combined_rows: List[Dict[str, Any]] = []
        for step in composite.steps:
            for row in step_results[step.step_id]["data"]:
                combined_rows.append({"consulta": step.step_id, **row})
        combined_df = pl.DataFrame(combined_rows) if combined_rows else pl.DataFrame()
        return {
            "error": None,
            "data": sanitize_for_json(combined_rows),
            "columns": combined_df.columns,
            "dataframe": combined_df,
            "zero_row_diagnostic": None,
            "step_results": step_results,
            "comparisons": comparisons_out,
        }
