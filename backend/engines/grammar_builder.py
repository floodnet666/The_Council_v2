from typing import Any, Dict, List

from schemas.query_plan import SUPPORTED_CHART_TYPES


_CALC_SLOTS = ["calc_1", "calc_2", "calc_3"]


def _gbnf_str_enum(items: List[str]) -> str:
    if not items:
        return '"\\"__none__\\""'
    escaped = [f'"\\"{item}\\""' for item in items]
    return " | ".join(escaped)


def build_dataset_json_schema(partition: Dict[str, Any]) -> Dict[str, Any]:
    """
    Build a dataset-constrained JSON Schema for OpenAI-compatible `response_format`
    in llama-server.exe, restricting column names to exact dataset identifiers (+ calc_1..3).
    """
    all_cols = list(partition.get("all_cols", []))
    numeric_cols = list(partition.get("numeric_cols", []))
    date_cols = list(partition.get("date_cols", []))
    id_cols = set(partition.get("id_cols", []))

    non_id_numeric = [c for c in numeric_cols if c not in id_cols] or numeric_cols
    all_plus_calc = all_cols + _CALC_SLOTS
    num_plus_calc = non_id_numeric + _CALC_SLOTS
    count_cols = ["*"] + all_plus_calc
    date_plus_calc = date_cols + _CALC_SLOTS

    scalar_schema = {"type": ["string", "number", "boolean", "null"]}
    alias_schema = {"type": "string", "pattern": "^[a-z][a-z0-9_]{0,39}$"}

    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "derived_columns": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "name": {"type": "string", "enum": _CALC_SLOTS},
                        "op": {
                            "type": "string",
                            "enum": ["add", "sub", "mul", "div", "abs", "date_diff_days", "date_part"],
                        },
                        "left": {"type": "string", "enum": all_plus_calc or ["*"]},
                        "right": {"type": ["string", "null"], "enum": (all_plus_calc + [None])},
                        "literal_value": {"type": ["number", "null"]},
                        "part": {
                            "type": ["string", "null"],
                            "enum": ["year", "month", "year_month", "weekday", "month_name", None],
                        },
                    },
                    "required": ["name", "op", "left"],
                },
            },
            "filters": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "column": {"type": "string", "enum": all_plus_calc or ["*"]},
                        "op": {
                            "type": "string",
                            "enum": [
                                "eq", "neq", "gt", "gte", "lt", "lte",
                                "in", "contains_ci", "is_null", "is_not_null",
                                "last_n_months", "last_n_days",
                            ],
                        },
                        "value": scalar_schema,
                        "values": {
                            "type": ["array", "null"],
                            "items": {"type": ["string", "number", "boolean"]},
                        },
                    },
                    "required": ["column", "op"],
                },
            },
            "group_by": {
                "type": "array",
                "items": {"type": "string", "enum": all_plus_calc or ["*"]},
            },
            "aggregations": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "op": {
                            "type": "string",
                            "enum": ["count", "sum", "mean", "median", "min", "max", "std", "quantile", "n_unique", "corr"],
                        },
                        "column": {
                            "type": "string",
                            "enum": count_cols,
                            "description": f"Numeric cols: {non_id_numeric}; Date cols: {date_plus_calc}; All: {all_plus_calc}",
                        },
                        "alias": alias_schema,
                        "column_b": {"type": ["string", "null"], "enum": (num_plus_calc + [None])},
                        "q": {"type": ["number", "null"]},
                    },
                    "required": ["op", "column", "alias"],
                },
            },
            "having": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "column": alias_schema,
                        "op": {
                            "type": "string",
                            "enum": [
                                "eq", "neq", "gt", "gte", "lt", "lte",
                                "in", "contains_ci", "is_null", "is_not_null",
                                "last_n_months", "last_n_days",
                            ],
                        },
                        "value": scalar_schema,
                        "values": {
                            "type": ["array", "null"],
                            "items": {"type": ["string", "number", "boolean"]},
                        },
                    },
                    "required": ["column", "op"],
                },
            },
            "select_columns": {
                "type": "array",
                "items": {"type": "string", "enum": all_plus_calc or ["*"]},
            },
            "distinct": {"type": "boolean"},
            "sort_by": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "column": {"type": "string", "pattern": "^[a-z][a-z0-9_]{0,39}$"},
                        "descending": {"type": "boolean"},
                    },
                    "required": ["column", "descending"],
                },
            },
            "limit": {"type": ["integer", "null"], "minimum": 1, "maximum": 5000},
            "chart_override": {
                "type": ["string", "null"],
                "enum": [*SUPPORTED_CHART_TYPES, None],
            },
            "unanswerable_reason": {"type": ["string", "null"]},
        },
        "required": ["derived_columns", "filters", "group_by", "aggregations", "select_columns", "sort_by"],
    }


def build_composite_json_schema(partition: Dict[str, Any]) -> Dict[str, Any]:
    """
    Build a dataset-constrained JSON Schema for CompositeQueryPlan (1..4 sub-queries
    + dependent step_filters + optional deterministic comparisons + unanswerable_reason).
    """
    plan_schema = build_dataset_json_schema(partition)
    all_plus_calc = list(partition.get("all_cols", [])) + _CALC_SLOTS
    ident_schema = {"type": "string", "pattern": "^[a-z][a-z0-9_]{0,39}$"}

    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "steps": {
                "type": "array",
                "minItems": 1,
                "maxItems": 4,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "step_id": ident_schema,
                        "purpose": {"type": "string"},
                        "step_filters": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "additionalProperties": False,
                                "properties": {
                                    "column": {"type": "string", "enum": all_plus_calc or ["*"]},
                                    "source_step": ident_schema,
                                    "source_column": {"type": "string", "enum": all_plus_calc or ["*"]},
                                },
                                "required": ["column", "source_step", "source_column"],
                            },
                        },
                        "plan": plan_schema,
                    },
                    "required": ["step_id", "plan"],
                },
            },
            "comparisons": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "left_step": ident_schema,
                        "right_step": ident_schema,
                        "key_column": {"type": "string", "enum": all_plus_calc or ["*"]},
                    },
                    "required": ["left_step", "right_step", "key_column"],
                },
            },
            "unanswerable_reason": {"type": ["string", "null"]},
        },
        "required": ["steps", "comparisons"],
    }


def build_dataset_gbnf(partition: Dict[str, Any]) -> str:
    """
    Compile a dataset-specific GBNF grammar for llama.cpp constrained decoding.
    Input column references are strictly closed-vocabulary (exact schema cols + calc_1..3).
    """
    all_cols = list(partition.get("all_cols", []))
    numeric_cols = list(partition.get("numeric_cols", []))
    date_cols = list(partition.get("date_cols", []))
    id_cols = set(partition.get("id_cols", []))

    non_id_numeric = [c for c in numeric_cols if c not in id_cols] or numeric_cols or all_cols
    all_plus_calc = all_cols + _CALC_SLOTS
    num_plus_calc = non_id_numeric + _CALC_SLOTS
    date_plus_calc = (date_cols or all_cols) + _CALC_SLOTS

    all_col_rule = _gbnf_str_enum(all_plus_calc)
    num_col_rule = _gbnf_str_enum(num_plus_calc)
    date_col_rule = _gbnf_str_enum(date_plus_calc)
    calc_slot_rule = _gbnf_str_enum(_CALC_SLOTS)
    count_col_rule = _gbnf_str_enum(["*"] + all_plus_calc)

    return f"""root ::= "{{" ws "\\"aggregations\\":" ws agg-list "," ws "\\"group_by\\":" ws col-list "," ws "\\"filters\\":" ws filter-list "," ws "\\"derived_columns\\":" ws derived-list "," ws "\\"having\\":" ws having-list "," ws "\\"select_columns\\":" ws col-list "," ws "\\"distinct\\":" ws bool "," ws "\\"sort_by\\":" ws sort-list "," ws "\\"limit\\":" ws int-or-null "," ws "\\"chart_override\\":" ws chart-or-null ws "}}" ws

all-col ::= {all_col_rule}
num-col ::= {num_col_rule}
date-col ::= {date_col_rule}
calc-name ::= {calc_slot_rule}
count-col ::= {count_col_rule}

derived-list ::= "[]" | "[" ws derived-item ("," ws derived-item)* ws "]"
derived-item ::= "{{" ws "\\"name\\":" ws calc-name "," ws "\\"op\\":" ws derived-op "," ws "\\"left\\":" ws all-col ("," ws "\\"right\\":" ws col-or-null)? ("," ws "\\"literal_value\\":" ws num-or-null)? ("," ws "\\"part\\":" ws part-or-null)? ws "}}"
derived-op ::= "\\"add\\"" | "\\"sub\\"" | "\\"mul\\"" | "\\"div\\"" | "\\"abs\\"" | "\\"date_diff_days\\"" | "\\"date_part\\""
part-or-null ::= "null" | "\\"year\\"" | "\\"month\\"" | "\\"year_month\\"" | "\\"weekday\\"" | "\\"month_name\\""

filter-list ::= "[]" | "[" ws filter-item ("," ws filter-item)* ws "]"
filter-item ::= "{{" ws "\\"column\\":" ws all-col "," ws "\\"op\\":" ws filter-op ("," ws "\\"value\\":" ws scalar-or-null)? ("," ws "\\"values\\":" ws scalar-list-or-null)? ws "}}"
having-list ::= "[]" | "[" ws having-item ("," ws having-item)* ws "]"
having-item ::= "{{" ws "\\"column\\":" ws ident-str "," ws "\\"op\\":" ws filter-op ("," ws "\\"value\\":" ws scalar-or-null)? ws "}}"
filter-op ::= "\\"eq\\"" | "\\"neq\\"" | "\\"gt\\"" | "\\"gte\\"" | "\\"lt\\"" | "\\"lte\\"" | "\\"in\\"" | "\\"contains_ci\\"" | "\\"is_null\\"" | "\\"is_not_null\\"" | "\\"last_n_months\\"" | "\\"last_n_days\\""

agg-list ::= "[]" | "[" ws agg-item ("," ws agg-item)* ws "]"
agg-item ::= agg-numeric | agg-any | agg-corr | agg-quantile
agg-numeric ::= "{{" ws "\\"op\\":" ws ("\\"sum\\"" | "\\"mean\\"" | "\\"median\\"" | "\\"std\\"") "," ws "\\"column\\":" ws num-col "," ws "\\"alias\\":" ws ident-str ws "}}"
agg-any ::= "{{" ws "\\"op\\":" ws ("\\"count\\"" | "\\"n_unique\\"" | "\\"min\\"" | "\\"max\\"") "," ws "\\"column\\":" ws count-col "," ws "\\"alias\\":" ws ident-str ws "}}"
agg-corr ::= "{{" ws "\\"op\\":" ws "\\"corr\\"" "," ws "\\"column\\":" ws num-col "," ws "\\"column_b\\":" ws num-col "," ws "\\"alias\\":" ws ident-str ws "}}"
agg-quantile ::= "{{" ws "\\"op\\":" ws "\\"quantile\\"" "," ws "\\"column\\":" ws num-col "," ws "\\"q\\":" ws number "," ws "\\"alias\\":" ws ident-str ws "}}"

col-list ::= "[]" | "[" ws all-col ("," ws all-col)* ws "]"
sort-list ::= "[]" | "[" ws sort-item ("," ws sort-item)* ws "]"
sort-item ::= "{{" ws "\\"column\\":" ws ident-str "," ws "\\"descending\\":" ws bool ws "}}"

col-or-null ::= "null" | all-col
chart-or-null ::= "null" | {_gbnf_str_enum(list(SUPPORTED_CHART_TYPES))}
ident-str ::= "\\"" [a-z][a-z0-9_]{{0,39}} "\\""
string ::= "\\"" ([^"\\\\\\x00-\\x1f] | "\\\\" (["\\\\/bfnrt] | "u" [0-9a-fA-F]{{4}}))* "\\""
number ::= ("-"? ([0-9] | [1-9][0-9]*)) ("." [0-9]+)?
int-or-null ::= "null" | [1-9][0-9]{{0,3}}
num-or-null ::= "null" | number
bool ::= "true" | "false"
scalar ::= string | number | bool
scalar-or-null ::= "null" | scalar
scalar-list-or-null ::= "null" | "[]" | "[" ws scalar ("," ws scalar)* ws "]"
ws ::= " "?
"""
