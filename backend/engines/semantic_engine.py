import re
from typing import Any, Dict, List, Literal, Tuple
import polars as pl

SemanticType = Literal["DATE", "ID", "MEASURE", "CATEGORY", "TEXT", "UNKNOWN"]

_NUMERIC_PLAIN_RE = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$")
_NUMERIC_US_THOUSANDS_RE = re.compile(r"^[+-]?\d{1,3}(?:,\d{3})+(?:\.\d+)?$")
_NUMERIC_EU_DECIMAL_RE = re.compile(r"^[+-]?\d{1,3}(?:\.\d{3})*,\d{1,4}$|^[+-]?\d+,\d{1,4}$")
_DATE_STRICT_RE = re.compile(
    r"^(?:\d{4}[-/]\d{1,2}[-/]\d{1,2}|\d{1,2}[-/]\d{1,2}[-/]\d{2,4})"
    r"(?:[ T]\d{1,2}:\d{2}(?::\d{2}(?:\.\d+)?)?)?$"
)


def _strip_currency(s: str) -> str:
    cleaned = s.strip()
    for prefix in ("R$", "$", "€", "£", "USD", "BRL"):
        if cleaned.startswith(prefix):
            cleaned = cleaned[len(prefix):].strip()
            break
    if cleaned.endswith(("$", "€", "£")):
        cleaned = cleaned[:-1].strip()
    return cleaned


def is_numeric_string(s: str) -> bool:
    """Return True when a string represents a plain, US-formatted, or currency number."""
    c = _strip_currency(s)
    if not c:
        return False
    return bool(
        _NUMERIC_PLAIN_RE.match(c)
        or _NUMERIC_US_THOUSANDS_RE.match(c)
        or _NUMERIC_EU_DECIMAL_RE.match(c)
    )


class SemanticEngine:
    """
    Engine to detect the semantic meaning of data columns.
    Uses word-bounded name heuristics and sample data validation.
    """

    PATTERNS = {
        "DATE": [
            r"(?:^|_)date(?:_|$)",
            r"(?:^|_)data(?:_|$)",
            r"(?:^|_)ts(?:_|$)",
            r"timestamp",
            r"(?:^|_)created(?:_|$)",
            r"(?:^|_)updated(?:_|$)",
            r"_at$",
            r"(?:^|_)ano(?:_|$)",
            r"(?:^|_)mes(?:_|$)",
            r"(?:^|_)dia(?:_|$)",
            r"(?:^|_)year(?:_|$)",
            r"(?:^|_)month(?:_|$)",
            r"(?:^|_)day(?:_|$)",
            r"(?:^|_)prazo(?:_|$)",
        ],
        "ID": [
            r"(?:^|_)id(?:_|$)",
            r"(?:^|_)code(?:_|$)",
            r"(?:^|_)key(?:_|$)",
            r"(?:^|_)pk(?:_|$)",
            r"(?:^|_)sku(?:_|$)",
            r"uuid",
            r"cnpj",
            r"cpf",
            r"matricula",
            r"identificador",
            r"(?:^|_)zip(?:_|$)",
            r"postal",
            r"(?:^|_)number$",
            r"(?:^|_)num(?:_|$)",
        ],
        "MEASURE": [
            r"price",
            r"valor",
            r"total",
            r"amount",
            r"qty",
            r"quantity",
            r"quantidade",
            r"preco",
            r"pre_o",
            r"soma",
            r"mean",
            r"avg",
            r"venda",
            r"lucro",
            r"custo",
            r"cost",
            r"retail",
            r"sold",
            r"volume",
            r"liters",
            r"gallon",
            r"pack",
            r"dollars",
            r"frete",
            r"desconto",
        ],
        "CATEGORY": [
            r"(?:^|_)type(?:_|$)",
            r"(?:^|_)tipo(?:_|$)",
            r"(?:^|_)cat(?:_|$)",
            r"categoria",
            r"category",
            r"group",
            r"grupo",
            r"status",
            r"(?:^|_)state(?:_|$)",
            r"(?:^|_)uf(?:_|$)",
            r"genero",
            r"gender",
            r"setor",
            r"(?:^|_)name(?:_|$)",
            r"nome",
            r"(?:^|_)city(?:_|$)",
            r"(?:^|_)county(?:_|$)",
        ],
    }

    def detect_semantic_types(self, df_sample: pl.DataFrame) -> Dict[str, Dict[str, Any]]:
        """Analyze a sample DataFrame and return semantic metadata for each column."""
        semantic_metadata: Dict[str, Dict[str, Any]] = {}
        schema = df_sample.schema

        for col in df_sample.columns:
            dtype = str(schema[col])
            values = df_sample[col].to_list()
            clean_values = [v for v in values if v is not None]

            is_effectively_numeric = False
            is_effectively_date = False

            if "String" in dtype or "Utf8" in dtype:
                non_empty = [str(v).strip() for v in clean_values if str(v).strip()]
                if non_empty:
                    num_matches = sum(1 for s in non_empty if is_numeric_string(s))
                    if (num_matches / len(non_empty)) >= 0.8:
                        is_effectively_numeric = True
                    else:
                        date_matches = sum(1 for s in non_empty if _DATE_STRICT_RE.match(s))
                        if (date_matches / len(non_empty)) >= 0.8:
                            is_effectively_date = True

            s_type, is_ambiguous, reason = self._infer_single_column(
                col,
                clean_values,
                dtype,
                is_effectively_numeric,
                is_effectively_date,
            )

            semantic_metadata[col] = {
                "semantic_type": s_type,
                "is_ambiguous": is_ambiguous,
                "ambiguity_reason": reason if is_ambiguous else None,
                "suggested_dtype": self._map_to_technical_type(
                    s_type,
                    dtype,
                    clean_values,
                    is_effectively_numeric,
                    is_effectively_date,
                ),
            }

        return semantic_metadata

    def _infer_single_column(
        self,
        name: str,
        values: List[Any],
        dtype: str,
        is_eff_numeric: bool = False,
        is_eff_date: bool = False,
    ) -> Tuple[SemanticType, bool, str]:
        name_lower = name.lower()
        clues = [
            s_type
            for s_type, patterns in self.PATTERNS.items()
            if any(re.search(p, name_lower) for p in patterns)
        ]

        total_count = len(values)
        unique_count = len(set(values)) if values else 0
        card_ratio = unique_count / total_count if total_count > 0 else 0.0

        non_empty_str = [str(v).strip() for v in values if v is not None and str(v).strip()]
        has_leading_zeroes = bool(
            non_empty_str
            and any(s.startswith("0") and len(s) > 1 and s.isdigit() for s in non_empty_str)
        )

        is_numeric = any(t in dtype for t in ["Int", "Float", "Decimal"]) or is_eff_numeric
        is_string = any(t in dtype for t in ["Utf8", "String"]) and not is_eff_numeric
        is_bool = "Bool" in dtype

        if "DATE" in clues or is_eff_date:
            final_type, ambig, reason = self._check_date(values, is_numeric, is_string, is_eff_date)
        elif "ID" in clues or has_leading_zeroes:
            final_type, ambig, reason = self._check_id(unique_count, total_count, card_ratio, is_numeric)
        elif "MEASURE" in clues:
            final_type, ambig, reason = self._check_measure(is_numeric)
        elif "CATEGORY" in clues:
            final_type, ambig, reason = self._check_category(unique_count, total_count, card_ratio, is_numeric)
        else:
            final_type, ambig, reason = self._fallback(
                values, total_count, unique_count, card_ratio, is_numeric, is_bool, is_string
            )

        if len(clues) > 1:
            ambig = True
            reason = f"Conflicting name clues: {clues}"

        return final_type, ambig, reason

    def _check_date(
        self, values: List[Any], is_numeric: bool, is_string: bool, is_eff_date: bool
    ) -> Tuple[SemanticType, bool, str]:
        if is_numeric:
            parsed_nums: List[float] = []
            for v in values:
                if v is None or str(v).strip() == "":
                    continue
                try:
                    parsed_nums.append(float(_strip_currency(str(v)).replace(",", "")))
                except ValueError:
                    return "MEASURE", True, "Column name suggests DATE but numeric parsing failed."
            if parsed_nums and all(1900 <= n <= 2100 for n in parsed_nums):
                return "DATE", False, ""
            return "MEASURE", True, "Column name suggests DATE but values are numeric outside typical year range."
        if is_string:
            if is_eff_date:
                return "DATE", False, ""
            non_empty = [str(v).strip() for v in values if v is not None and str(v).strip()]
            if non_empty and (sum(1 for s in non_empty if _DATE_STRICT_RE.match(s)) / len(non_empty)) >= 0.8:
                return "DATE", False, ""
            return "TEXT", True, "Column name suggests DATE but string values don't match date patterns."
        return "DATE", False, ""

    def _check_id(
        self, unique_count: int, total_count: int, card_ratio: float, is_numeric: bool
    ) -> Tuple[SemanticType, bool, str]:
        min_id_ratio = 0.85 if total_count < 100 else 0.95 if total_count > 1000 else 0.9
        if is_numeric:
            if card_ratio > min_id_ratio or unique_count > 20:
                return "ID", False, ""
            return "CATEGORY", True, f"Numeric ID with low cardinality ({unique_count} uniques) behaves more like a CATEGORY."
        return "ID", False, ""

    def _check_measure(self, is_numeric: bool) -> Tuple[SemanticType, bool, str]:
        if is_numeric:
            return "MEASURE", False, ""
        return "TEXT", True, "Name suggests MEASURE but data is non-numeric."

    def _check_category(
        self, unique_count: int, total_count: int, card_ratio: float, is_numeric: bool
    ) -> Tuple[SemanticType, bool, str]:
        max_cat_ratio = 0.3 if total_count < 100 else 0.15 if total_count > 1000 else 0.2
        if is_numeric and card_ratio > max_cat_ratio and unique_count > 20:
            return "ID", False, ""
        if is_numeric and unique_count > (total_count * 0.5) and total_count > 10:
            return "CATEGORY", True, "Name suggests CATEGORY but numeric data has very high cardinality."
        return "CATEGORY", False, ""

    def _fallback(
        self,
        values: List[Any],
        total_count: int,
        unique_count: int,
        card_ratio: float,
        is_numeric: bool,
        is_bool: bool,
        is_string: bool,
    ) -> Tuple[SemanticType, bool, str]:
        if is_numeric:
            return "MEASURE", False, ""
        if is_bool:
            return "CATEGORY", False, ""
        if is_string:
            non_empty = [str(v).lower().strip() for v in values if v is not None and str(v).strip()]
            if non_empty and set(non_empty).issubset({"true", "false", "t", "f"}):
                return "CATEGORY", False, ""
            avg_len = sum(len(str(v)) for v in values) / total_count if total_count > 0 else 0.0
            if unique_count < 500 and card_ratio < 0.5:
                return "CATEGORY", False, ""
            if card_ratio > 0.9 and avg_len < 15:
                return "ID", True, "Inferred ID from short unique strings, but no name clue found."
            return "TEXT", False, ""
        return "UNKNOWN", False, ""

    def _map_to_technical_type(
        self,
        semantic_type: SemanticType,
        current_dtype: str,
        sample_values: List[Any],
        is_eff_numeric: bool = False,
        is_eff_date: bool = False,
    ) -> str:
        """Suggest the best technical Polars type without casting integer years to Date."""
        if semantic_type == "DATE":
            if is_eff_date or any(t in current_dtype for t in ["Date", "Datetime"]):
                return "Date"
            if any(t in current_dtype for t in ["Int", "Float", "Decimal"]) or is_eff_numeric:
                return "Int64"
            return "Date"
        if semantic_type == "CATEGORY":
            non_empty = [str(v).lower().strip() for v in sample_values if v is not None and str(v).strip()]
            if non_empty and set(non_empty).issubset({"true", "false", "t", "f"}):
                return "Boolean"
            return "Categorical"
        if semantic_type == "MEASURE":
            if is_eff_numeric:
                valid_nums = [
                    str(v).strip()
                    for v in sample_values
                    if v is not None and str(v).strip() and is_numeric_string(str(v))
                ]
                non_empty = [_strip_currency(s) for s in valid_nums]
                if any("." in s or "," in s and _NUMERIC_EU_DECIMAL_RE.match(s) or "e" in s.lower() for s in non_empty):
                    return "Float64"
                if any(s.startswith(("$", "R$", "€", "£")) for s in valid_nums):
                    return "Float64"
                return "Int64"
            return "Float64" if "Float" in current_dtype or "Decimal" in current_dtype else "Int64"
        if semantic_type == "ID":
            return "String"
        return current_dtype

    def get_casting_plan(self, semantic_metadata: Dict[str, Dict[str, Any]]) -> Dict[str, pl.DataType]:
        """Return a dictionary of columns and the Polars types they should be cast to."""
        plan: Dict[str, pl.DataType] = {}
        type_map: Dict[str, pl.DataType] = {
            "Date": pl.Date,
            "Categorical": pl.Categorical,
            "Float64": pl.Float64,
            "Int64": pl.Int64,
            "String": pl.String,
            "Boolean": pl.Boolean,
        }

        for col, meta in semantic_metadata.items():
            suggested = meta["suggested_dtype"]
            if suggested in type_map:
                plan[col] = type_map[suggested]

        return plan
