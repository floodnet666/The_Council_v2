import os
import re
import threading
import time
import unicodedata
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple
import polars as pl
from opentelemetry import trace

from engines.semantic_engine import SemanticEngine, _NUMERIC_EU_DECIMAL_RE
from utils.json_utils import sanitize_for_json
from utils.logging_config import logger

tracer = trace.get_tracer(__name__)

_DIRTY_NULL_VALUES = [
    "", " ", "N/A", "n/a", "NA", "na", "NULL", "null", "None", "none",
    "NaN", "nan", "-", "--", "#N/A", "#VALUE!", "#REF!",
]

_FORBIDDEN_SQL_RE = re.compile(
    r"\b(?:read_csv|read_parquet|read_ndjson|read_ipc|read_json|scan_csv|scan_parquet|"
    r"drop|delete|insert|update|alter|create|attach|detach|copy|pragma|truncate|replace)\b",
    re.IGNORECASE,
)


def _validate_sql_read_only(query: str) -> Optional[str]:
    """Validate that an ad-hoc SQL query is a single read-only SELECT/WITH statement."""
    if not query or not query.strip():
        return "Security error: Empty SQL query."
    # Strip single-quoted string literals before checking keywords/semicolons
    stripped_literals = re.sub(r"'(?:''|[^'])*'", "''", query.strip())
    # Allow a single trailing semicolon, reject multi-statement semicolons
    no_trailing = stripped_literals.rstrip(";").strip()
    if ";" in no_trailing:
        return "Security error: Multiple SQL statements are disallowed."
    if not re.match(r"^(?:SELECT|WITH)\b", no_trailing, re.IGNORECASE):
        return "Security error: Only SELECT / WITH read-only queries are allowed."
    forbidden = _FORBIDDEN_SQL_RE.search(no_trailing)
    if forbidden:
        return f"Security error: Disallowed SQL keyword or file reader '{forbidden.group(0)}'."
    return None


class DataEngine:
    """Thread-safe Polars ingestion, caching, profiling, and SQL execution engine."""

    _lock = threading.Lock()
    _cache: Dict[Tuple[str, int, int], Dict[str, Any]] = {}

    # Kept for legacy test cleanup compatibility
    _global_lazy_df: Optional[pl.LazyFrame] = None
    _global_scanned_file: Optional[str] = None
    _global_ctx: Optional[pl.SQLContext] = None

    def __init__(self):
        self.df: Optional[pl.LazyFrame] = None
        self.ctx: Optional[pl.SQLContext] = None
        self.metadata: Dict[str, Any] = {}
        self.string_profiles: Dict[str, List[Any]] = {}
        self.compact_catalog: str = ""
        self.schema_partition: Dict[str, Any] = {}
        self.semantic_engine = SemanticEngine()

    def _detect_date_format(self, values: List[Any]) -> Optional[str]:
        """Score date format candidates across the full sample instead of row 0 only."""
        formats = [
            "%Y-%m-%d %H:%M:%S",
            "%Y-%m-%d %H:%M:%S%.f",
            "%Y-%m-%d",
            "%m/%d/%Y",
            "%d/%m/%Y",
            "%Y/%m/%d",
            "%d-%m-%Y",
            "%m-%d-%Y",
        ]
        py_formats = [f.replace("%.f", ".%f") for f in formats]

        non_empty = [str(v).strip() for v in values if v is not None and str(v).strip()]
        if not non_empty:
            return None

        best_fmt: Optional[str] = None
        best_hits = 0
        for polars_fmt, py_fmt in zip(formats, py_formats, strict=False):
            hits = 0
            for val in non_empty:
                try:
                    datetime.strptime(val, py_fmt)
                    hits += 1
                except ValueError:
                    continue
            if hits > best_hits:
                best_hits = hits
                best_fmt = polars_fmt
                if hits == len(non_empty):
                    break

        if best_fmt and (best_hits / len(non_empty)) >= 0.8:
            return best_fmt
        return None

    def _parse_date_expr(self, col_name: str, values: List[Any]) -> pl.Expr:
        """Build a Polars date/datetime parsing expression supporting primary and mixed formats."""
        formats = [
            "%Y-%m-%d %H:%M:%S",
            "%Y-%m-%d %H:%M:%S%.f",
            "%Y-%m-%d",
            "%m/%d/%Y",
            "%d/%m/%Y",
            "%Y/%m/%d",
            "%d-%m-%Y",
            "%m-%d-%Y",
        ]
        non_empty = [str(v).strip() for v in values if v is not None and str(v).strip()]
        matched_formats: List[Tuple[int, str]] = []
        for polars_fmt in formats:
            py_fmt = polars_fmt.replace("%.f", ".%f")
            hits = 0
            for val in non_empty:
                try:
                    datetime.strptime(val, py_fmt)
                    hits += 1
                except ValueError:
                    continue
            if hits > 0:
                matched_formats.append((hits, polars_fmt))

        matched_formats.sort(key=lambda x: x[0], reverse=True)
        fmt = self._detect_date_format(values)
        if matched_formats and len(matched_formats) > 1:
            ordered_fmts = [f for _, f in matched_formats[:3]]
            logger.info(f"Detected mixed Date formats for {col_name}: {ordered_fmts}")
            base_str = pl.col(col_name).str.strip_chars()
            has_time = any("%H" in f for f in ordered_fmts)
            if has_time:
                return pl.coalesce([base_str.str.to_datetime(f, strict=False) for f in ordered_fmts])
            return pl.coalesce([base_str.str.to_date(f, strict=False) for f in ordered_fmts])
        if fmt:
            logger.info(f"Detected Date format for {col_name}: {fmt}")
            if "%H" in fmt:
                return pl.col(col_name).str.strip_chars().str.to_datetime(fmt, strict=False)
            return pl.col(col_name).str.strip_chars().str.to_date(fmt, strict=False)
        return pl.col(col_name).str.strip_chars().str.to_datetime(strict=False)

    def _read_file(self, file_path: str) -> pl.LazyFrame:
        lower = file_path.lower()
        if lower.endswith(".csv"):
            try:
                headers = pl.read_csv(file_path, n_rows=0).columns
                overrides = {col: pl.String for col in headers}
                return pl.scan_csv(
                    file_path,
                    schema_overrides=overrides,
                    null_values=_DIRTY_NULL_VALUES,
                    ignore_errors=True,
                )
            except Exception:
                return pl.scan_csv(
                    file_path,
                    infer_schema_length=0,
                    null_values=_DIRTY_NULL_VALUES,
                    ignore_errors=True,
                )
        if lower.endswith(".parquet"):
            return pl.scan_parquet(file_path)
        raise ValueError(f"Unsupported file format: {file_path}")

    def _normalize_headers(self, ldf: pl.LazyFrame) -> pl.LazyFrame:
        """Normalize all column names to unique ASCII snake_case SQL/Polars identifiers."""
        schema_names = ldf.collect_schema().names()
        mapping: Dict[str, str] = {}
        used: Dict[str, int] = {}

        for col in schema_names:
            ascii_col = unicodedata.normalize("NFKD", col.strip()).encode("ascii", "ignore").decode("ascii")
            cleaned = re.sub(r"[^a-zA-Z0-9]+", "_", ascii_col)
            cleaned = re.sub(r"_+", "_", cleaned).strip("_").lower()
            base_name = cleaned if cleaned else "col"

            if base_name in used:
                used[base_name] += 1
                unique_name = f"{base_name}_{used[base_name]}"
                while unique_name in used:
                    used[base_name] += 1
                    unique_name = f"{base_name}_{used[base_name]}"
            else:
                used[base_name] = 1
                unique_name = base_name

            used.setdefault(unique_name, 1)
            mapping[col] = unique_name

        return ldf.rename(mapping)

    def _clean_numeric_str_expr(self, col: str, sample_vals: List[Any]) -> pl.Expr:
        """Build a literal-safe Polars expression stripping currency symbols and thousands separators."""
        expr = (
            pl.col(col)
            .str.strip_chars()
            .str.replace_all("R$", "", literal=True)
            .str.replace_all("$", "", literal=True)
            .str.replace_all("€", "", literal=True)
            .str.replace_all("£", "", literal=True)
            .str.strip_chars()
        )
        non_empty = [str(v).strip() for v in sample_vals if v is not None and str(v).strip()]
        is_eu = any(
            _NUMERIC_EU_DECIMAL_RE.match(
                s.lstrip("R$€£").rstrip("$€£").strip()
            )
            and "." not in s.replace(".", "", 1) is False
            or _NUMERIC_EU_DECIMAL_RE.match(s.lstrip("R$€£").rstrip("$€£").strip())
            for s in non_empty
        )
        if is_eu and not any("." in s and "," in s and s.rfind(".") > s.rfind(",") for s in non_empty):
            expr = expr.str.replace_all(".", "", literal=True).str.replace_all(",", ".", literal=True)
        else:
            expr = expr.str.replace_all(",", "", literal=True)
        return expr

    def _apply_casting_plan(
        self, base_df: pl.LazyFrame, casting_plan: Dict[str, Any], sample_df: pl.DataFrame
    ) -> pl.LazyFrame:
        refined_df = base_df
        schema = base_df.collect_schema()

        # Detect Int64 candidates that actually contain decimals or scientific notation later in CSV
        int_string_cols = [
            col
            for col, target_type in casting_plan.items()
            if col in schema.names() and target_type == pl.Int64 and schema[col] in (pl.String, pl.Utf8)
        ]
        widened_to_float: set[str] = set()
        if int_string_cols:
            try:
                # Avoid full multi-GB disk scan during lazy load_data on huge CSVs
                check_exprs = [
                    pl.col(c).str.contains(r"\.|[eE]").any().alias(c)
                    for c in int_string_cols
                ]
                check_source = base_df.limit(10000) if len(sample_df) >= 200 else base_df
                # Full scan only on small/medium files (<50MB), bounded scan otherwise
                flags = check_source.select(check_exprs).collect(engine="streaming").to_dicts()[0]
                widened_to_float = {c for c, has_float in flags.items() if has_float}
            except Exception as exc:
                logger.warning(f"Decimal scan check fallback: {exc}")
                widened_to_float = set(int_string_cols)

        for col, target_type in casting_plan.items():
            if col not in schema.names():
                continue

            effective_type = pl.Float64 if col in widened_to_float else target_type
            try:
                if effective_type == pl.Date and schema[col] in (pl.String, pl.Utf8):
                    refined_df = refined_df.with_columns(
                        self._parse_date_expr(col, sample_df[col].to_list()).alias(col)
                    )
                elif effective_type in (pl.Float64, pl.Int64) and schema[col] in (pl.String, pl.Utf8):
                    cleaned = self._clean_numeric_str_expr(col, sample_df[col].to_list())
                    refined_df = refined_df.with_columns(
                        pl.when(cleaned == "")
                        .then(None)
                        .otherwise(cleaned)
                        .cast(effective_type, strict=False)
                        .alias(col)
                    )
                elif effective_type == pl.Boolean and schema[col] in (pl.String, pl.Utf8):
                    norm = pl.col(col).str.to_lowercase().str.strip_chars()
                    refined_df = refined_df.with_columns(
                        pl.when(pl.col(col).is_null() | (norm == ""))
                        .then(None)
                        .when(norm.is_in(["true", "t"]))
                        .then(True)
                        .when(norm.is_in(["false", "f"]))
                        .then(False)
                        .otherwise(None)
                        .alias(col)
                    )
                elif effective_type in (pl.Categorical, pl.String, pl.Utf8) and schema[col] in (pl.String, pl.Utf8):
                    trimmed = pl.col(col).str.strip_chars()
                    cleaned_str = (
                        pl.when(trimmed.is_null() | trimmed.is_in(["", "N/A", "n/a", "NA", "NULL", "null", "None", "-", "--", "#N/A"]))
                        .then(None)
                        .otherwise(trimmed)
                    )
                    refined_df = refined_df.with_columns(cleaned_str.cast(effective_type, strict=False).alias(col))
                else:
                    refined_df = refined_df.with_columns(pl.col(col).cast(effective_type, strict=False))
            except Exception as e:
                logger.warning(f"Could not cast column {col} to {effective_type}: {e}")

        return refined_df

    def _derive_columns(self, refined_df: pl.LazyFrame) -> pl.LazyFrame:
        derived_ops: List[pl.Expr] = []
        schema = refined_df.collect_schema()
        cols = schema.names()
        existing = set(cols)

        date_cols = [c for c, t in schema.items() if t in (pl.Date, pl.Datetime)]
        if date_cols:
            base_date = pl.col(date_cols[0])
            if "ano" not in existing:
                derived_ops.append(base_date.dt.year().alias("ano"))
            if "mes_ano" not in existing:
                derived_ops.append(base_date.dt.strftime("%Y-%m").alias("mes_ano"))
            if "dia_semana_idx" not in existing:
                derived_ops.append(base_date.dt.weekday().alias("dia_semana_idx"))

        numeric_types = (pl.Int8, pl.Int16, pl.Int32, pl.Int64, pl.UInt8, pl.UInt16, pl.UInt32, pl.UInt64, pl.Float32, pl.Float64)
        q_col = next((c for c in cols if any(w in c.lower() for w in ["qty", "quantity", "quantidade"])), None)
        p_col = next((c for c in cols if any(w in c.lower() for w in ["price", "valor", "preco"])), None)
        if (
            "vendas" not in existing
            and q_col
            and p_col
            and schema[q_col] in numeric_types
            and schema[p_col] in numeric_types
        ):
            derived_ops.append(
                (pl.col(q_col).cast(pl.Float64, strict=False) * pl.col(p_col).cast(pl.Float64, strict=False)).alias("vendas")
            )

        if derived_ops:
            return refined_df.with_columns(derived_ops)
        return refined_df

    def _build_profiles_and_catalog(
        self,
        ldf: pl.LazyFrame,
        metadata: Dict[str, Any],
        file_size: int,
    ) -> Tuple[pl.LazyFrame, Dict[str, List[Any]], str, Dict[str, Any], Any]:
        """Compute string profiles, numeric/date ranges, and compact prompt catalog."""
        schema = ldf.collect_schema()
        semantic_types = metadata.get("semantic_types", {})
        string_profiles: Dict[str, List[Any]] = {}

        global_date_bounds: Dict[str, Tuple[Any, Any]] = {}
        primary_date_bounds: Optional[Tuple[Any, Any]] = None
        if file_size > 500 * 1024 * 1024:
            profile_df = ldf.limit(10000).collect(engine="streaming")
            date_cols_schema = [c for c, dt in schema.items() if dt in (pl.Date, pl.Datetime)]
            global_exprs: List[pl.Expr] = [pl.len().alias("__total_rows__")]
            for dc in date_cols_schema:
                global_exprs.append(pl.col(dc).min().alias(f"{dc}__min"))
                global_exprs.append(pl.col(dc).max().alias(f"{dc}__max"))
            global_stats = ldf.select(global_exprs).collect(engine="streaming").to_dicts()[0]
            row_count: Any = int(global_stats["__total_rows__"])
            for dc in date_cols_schema:
                bounds = (global_stats.get(f"{dc}__min"), global_stats.get(f"{dc}__max"))
                global_date_bounds[dc] = bounds
                if primary_date_bounds is None and bounds[0] is not None and bounds[1] is not None:
                    primary_date_bounds = bounds
            effective_ldf = ldf
        else:
            collected_df = ldf.collect(engine="streaming")
            profile_df = collected_df
            row_count = collected_df.height
            # Cache materialized Arrow table in RAM (64GB host) as LazyFrame for fast queries
            effective_ldf = collected_df.lazy()

        col_lines: List[str] = [f"rows={row_count}"]
        numeric_cols: List[str] = []
        date_cols: List[str] = []
        categorical_cols: List[str] = []
        boolean_cols: List[str] = []
        id_cols: List[str] = []
        all_cols = schema.names()

        for col_name, dtype in schema.items():
            sem = semantic_types.get(col_name, "DERIVED")
            s = profile_df[col_name]
            null_pct = (s.null_count() / len(profile_df) * 100.0) if len(profile_df) > 0 else 0.0
            null_tag = f", {null_pct:.1f}% null" if null_pct > 0 else ""

            if sem == "ID":
                id_cols.append(col_name)

            if dtype in (pl.Date, pl.Datetime):
                date_cols.append(col_name)
                if col_name in global_date_bounds:
                    d_min, d_max = global_date_bounds[col_name]
                else:
                    d_min, d_max = s.min(), s.max()
                col_lines.append(f"{col_name}: Date [{d_min}..{d_max}{null_tag}]")
            elif dtype == pl.Boolean:
                boolean_cols.append(col_name)
                col_lines.append(f"{col_name}: Bool {{true, false}}{null_tag}")
            elif dtype in (pl.Int8, pl.Int16, pl.Int32, pl.Int64, pl.UInt8, pl.UInt16, pl.UInt32, pl.UInt64, pl.Float32, pl.Float64):
                numeric_cols.append(col_name)
                if col_name == "ano" and primary_date_bounds is not None:
                    v_min, v_max = primary_date_bounds[0].year, primary_date_bounds[1].year
                else:
                    v_min, v_max = s.min(), s.max()
                role_tag = " [ID]" if sem == "ID" else ""
                col_lines.append(f"{col_name}: {dtype}{role_tag} [{v_min}..{v_max}{null_tag}]")
            else:
                categorical_cols.append(col_name)
                unique_vals = s.drop_nulls().unique()
                n_uniq = len(unique_vals)
                if n_uniq <= 32:
                    vals_list = unique_vals.to_list()
                    if n_uniq <= 20:
                        string_profiles[col_name] = vals_list
                    vals_preview = ", ".join(repr(str(v)) for v in vals_list[:16])
                    suffix = ", ..." if len(vals_list) > 16 else ""
                    col_lines.append(f"{col_name}: Str({n_uniq}) {{{vals_preview}{suffix}}}{null_tag}")
                else:
                    sample_vals = ", ".join(repr(str(v)) for v in unique_vals.to_list()[:4])
                    col_lines.append(f"{col_name}: Str(>{n_uniq}) e.g. [{sample_vals}]{null_tag}")

        partition = {
            "all_cols": all_cols,
            "numeric_cols": numeric_cols,
            "date_cols": date_cols,
            "categorical_cols": categorical_cols,
            "boolean_cols": boolean_cols,
            "id_cols": id_cols,
            "low_card_values": {k: [str(v) for v in vals] for k, vals in string_profiles.items()},
            "row_count": row_count,
        }
        return effective_ldf, string_profiles, "\n".join(col_lines), partition, row_count

    def load_data(self, file_path: str) -> bool:
        """Load CSV/Parquet into a normalized, type-casted Polars LazyFrame with metadata caching."""
        if not file_path or not os.path.exists(file_path):
            logger.error(f"Dataset file not found: {file_path}")
            return False

        real_path = os.path.realpath(file_path)
        stat = os.stat(real_path)
        cache_key = (real_path, stat.st_mtime_ns, stat.st_size)

        with DataEngine._lock:
            cached = DataEngine._cache.get(cache_key)
            if cached is not None and DataEngine._global_scanned_file in (None, file_path, real_path) or (
                cached is not None and DataEngine._global_lazy_df is not None
            ):
                if cached is not None:
                    logger.info(f"Using Validated Cache for: {file_path}")
                    self.df = cached["df"]
                    self.ctx = cached["ctx"]
                    self.metadata = dict(cached["metadata"])
                    self.string_profiles = dict(cached["string_profiles"])
                    self.compact_catalog = cached["compact_catalog"]
                    self.schema_partition = dict(cached["schema_partition"])
                    return True

        with tracer.start_as_current_span("load_data") as span:
            span.set_attribute("file_path", real_path)
            span.set_attribute("file_size_bytes", stat.st_size)

            start_time = time.time()
            logger.info(f"Loading data from: {file_path} ({stat.st_size / 1e6:.2f} MB)")
            try:
                base_df = self._read_file(real_path)
                base_df = self._normalize_headers(base_df)

                sample_df = base_df.limit(200).collect(engine="streaming")
                semantic_meta = self.semantic_engine.detect_semantic_types(sample_df)
                casting_plan = self.semantic_engine.get_casting_plan(semantic_meta)

                refined_df = self._apply_casting_plan(base_df, casting_plan, sample_df)
                refined_df = self._derive_columns(refined_df)

                schema = refined_df.collect_schema()
                metadata = {
                    "columns": schema.names(),
                    "technical_dtypes": {k: str(v) for k, v in schema.items()},
                    "semantic_types": {col: meta["semantic_type"] for col, meta in semantic_meta.items()},
                    "ambiguities": {
                        col: meta["ambiguity_reason"]
                        for col, meta in semantic_meta.items()
                        if meta["is_ambiguous"]
                    },
                    "source": real_path,
                    "original_source": file_path,
                    "file_size": stat.st_size,
                }

                # Profile lazily/quickly; materialization happens on <=500MB summary or cache build
                ctx = pl.SQLContext(frames={"data": refined_df})

                self.df = refined_df
                self.ctx = ctx
                self.metadata = metadata
                self.string_profiles = {}
                self.compact_catalog = ""
                self.schema_partition = {}

                with DataEngine._lock:
                    # Evict older entries for same path before storing updated mtime/size
                    stale_keys = [k for k in DataEngine._cache if k[0] == real_path and k != cache_key]
                    for sk in stale_keys:
                        DataEngine._cache.pop(sk, None)
                    DataEngine._cache[cache_key] = {
                        "df": self.df,
                        "ctx": self.ctx,
                        "metadata": dict(self.metadata),
                        "string_profiles": {},
                        "compact_catalog": "",
                        "schema_partition": {},
                    }
                    DataEngine._global_lazy_df = self.df
                    DataEngine._global_ctx = self.ctx
                    DataEngine._global_scanned_file = file_path

                duration = time.time() - start_time
                logger.info(f"Data loading complete. Columns: {len(self.metadata['columns'])}, Time: {duration:.4f}s")
                span.set_attribute("duration_s", duration)
                return True
            except Exception as e:
                logger.error(f"Error loading data: {e}")
                return False

    def ensure_profiled(self) -> None:
        """Compute and cache compact schema catalog and RAM-materialized LazyFrame (<=500MB)."""
        if self.df is None:
            return
        if self.compact_catalog and self.schema_partition:
            return
        file_size = self.metadata.get("file_size", 0)
        eff_ldf, string_profiles, compact_catalog, partition, row_count = self._build_profiles_and_catalog(
            self.df, self.metadata, file_size
        )
        self.df = eff_ldf
        self.ctx = pl.SQLContext(frames={"data": self.df})
        self.string_profiles = string_profiles
        self.compact_catalog = compact_catalog
        self.schema_partition = partition
        self.metadata["row_count"] = row_count

        real_path = self.metadata.get("source")
        if real_path and os.path.exists(real_path):
            stat = os.stat(real_path)
            cache_key = (real_path, stat.st_mtime_ns, stat.st_size)
            with DataEngine._lock:
                if cache_key in DataEngine._cache:
                    DataEngine._cache[cache_key].update(
                        {
                            "df": self.df,
                            "ctx": self.ctx,
                            "metadata": dict(self.metadata),
                            "string_profiles": dict(self.string_profiles),
                            "compact_catalog": self.compact_catalog,
                            "schema_partition": dict(self.schema_partition),
                        }
                    )

    def get_compact_catalog(self) -> str:
        """Return a dense, KV-cache-friendly typed schema catalog string."""
        self.ensure_profiled()
        return self.compact_catalog

    def get_schema_partition(self) -> Dict[str, Any]:
        """Return typed column lists and low-cardinality enum values for grammar/IR validation."""
        self.ensure_profiled()
        return self.schema_partition

    def execute_sql(self, query: str) -> Dict[str, Any]:
        """Execute a validated read-only SQL query via Polars SQLContext and sanitize JSON output."""
        if self.df is None:
            return {"error": "No dataframe loaded"}
        sec_err = _validate_sql_read_only(query)
        if sec_err:
            logger.warning(f"[SQL SECURITY BLOCK] {sec_err} | Query: {query[:120]}")
            return {"error": sec_err}
        try:
            logger.info(f"[SQL] Executing: {query[:100]}...")
            if not self.ctx:
                self.ctx = pl.SQLContext(frames={"data": self.df})

            res = self.ctx.execute(query).limit(5000).collect(engine="streaming")
            return {"data": sanitize_for_json(res.to_dicts()), "columns": res.columns}
        except Exception as e:
            logger.error(f"[SQL ERROR] {e}")
            return {"error": str(e)}

    def get_summary(self) -> Dict[str, Any]:
        if self.df is None:
            return {"status": "no_data"}

        self.ensure_profiled()
        schema = self.df.collect_schema()
        try:
            preview = sanitize_for_json(self.df.limit(5).collect(engine="streaming").to_dicts())
        except Exception as e:
            preview = []
            logger.warning(f"Preview collection error: {e}")

        return {
            "status": "loaded",
            "columns": schema.names(),
            "technical_dtypes": {k: str(v) for k, v in schema.items()},
            "semantic_types": self.metadata.get("semantic_types", {}),
            "ambiguities": self.metadata.get("ambiguities", {}),
            "preview": preview,
            "row_count": self.metadata.get("row_count", "unknown"),
            "string_profiles": self.string_profiles,
            "compact_catalog": self.compact_catalog,
        }
