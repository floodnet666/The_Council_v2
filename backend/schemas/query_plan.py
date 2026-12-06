from typing import List, Literal, Optional, Union
from pydantic import BaseModel, Field


ScalarValue = Union[str, float, int, bool]

SUPPORTED_CHART_TYPES = (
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
)

ChartType = Literal[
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
]


class DerivedColumnSpec(BaseModel):
    """Deterministic derived column expression compiled to native Polars."""

    name: str = Field(description="Snake_case identifier for the new derived column (e.g. calc_1).")
    op: Literal["add", "sub", "mul", "div", "abs", "date_diff_days", "date_part"] = Field(
        description="Operation to compute the derived column."
    )
    left: str = Field(description="Left input column name (must exist in schema or prior derived_columns).")
    right: Optional[str] = Field(
        default=None,
        description="Right input column name for binary ops (add/sub/mul/div/date_diff_days).",
    )
    literal_value: Optional[float] = Field(
        default=None,
        description="Optional numeric constant for arithmetic ops when right is omitted.",
    )
    part: Optional[Literal["year", "month", "year_month", "weekday", "month_name"]] = Field(
        default=None,
        description="Temporal component to extract when op == 'date_part'.",
    )


class FilterSpec(BaseModel):
    """Row-level or post-aggregation predicate."""

    column: str = Field(description="Column name (or aggregation alias inside HAVING).")
    op: Literal[
        "eq",
        "neq",
        "gt",
        "gte",
        "lt",
        "lte",
        "in",
        "contains_ci",
        "is_null",
        "is_not_null",
        "last_n_months",
        "last_n_days",
    ] = Field(
        description="Comparison operator."
    )
    value: Optional[ScalarValue] = Field(
        default=None,
        description="Comparison value for eq/neq/gt/gte/lt/lte/contains_ci, or integer N >= 1 for last_n_months/last_n_days.",
    )
    values: Optional[List[ScalarValue]] = Field(
        default=None,
        description="List of candidate values when op == 'in'.",
    )


class AggregationSpec(BaseModel):
    """Deterministic aggregation specification."""

    op: Literal["count", "sum", "mean", "median", "min", "max", "std", "quantile", "n_unique", "corr"] = Field(
        description="Aggregation function."
    )
    column: str = Field(description="Target column name (use '*' only for count).")
    alias: str = Field(description="Output column alias in snake_case.")
    column_b: Optional[str] = Field(
        default=None,
        description="Second numeric column required when op == 'corr'.",
    )
    q: Optional[float] = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description="Quantile probability in [0, 1] when op == 'quantile'.",
    )


class SortSpec(BaseModel):
    """Sort specification."""

    column: str = Field(description="Column or aggregation alias to sort by.")
    descending: bool = Field(default=True, description="True for descending, False for ascending.")


class QueryPlan(BaseModel):
    """Typed Relational IR compiled deterministically into Polars LazyFrame operations."""

    derived_columns: List[DerivedColumnSpec] = Field(default_factory=list)
    filters: List[FilterSpec] = Field(default_factory=list)
    group_by: List[str] = Field(default_factory=list)
    aggregations: List[AggregationSpec] = Field(default_factory=list)
    having: List[FilterSpec] = Field(default_factory=list)
    select_columns: List[str] = Field(default_factory=list)
    distinct: bool = Field(default=False)
    sort_by: List[SortSpec] = Field(default_factory=list)
    limit: Optional[int] = Field(default=None, ge=1, le=5000)
    chart_override: Optional[ChartType] = Field(default=None)
    normalize_case: bool = Field(
        default=True,
        description="Consolidate case/whitespace variants in string/categorical group_by columns.",
    )
    unanswerable_reason: Optional[str] = Field(
        default=None,
        description="Non-null ONLY if the requested metric or column does not exist and cannot be derived from Dataset Catalog.",
    )


class StepFilterSpec(BaseModel):
    """Filter current sub-query using distinct entity values returned by an earlier step."""

    column: str = Field(description="Column in current step to filter.")
    source_step: str = Field(description="step_id of a prior step in CompositeQueryPlan.")
    source_column: str = Field(description="Column name in source_step output to extract allowed values.")


class NamedQueryStep(BaseModel):
    """Single named analytical sub-query inside a CompositeQueryPlan."""

    step_id: str = Field(description="Short snake_case identifier for this sub-query (e.g. top5_qty).")
    purpose: str = Field(default="", description="Brief description of what this step computes.")
    step_filters: List[StepFilterSpec] = Field(
        default_factory=list,
        description="Optional dependent filters referencing results from earlier steps.",
    )
    plan: QueryPlan


class RankComparisonSpec(BaseModel):
    """Deterministic set/order comparison between two NamedQueryStep outputs."""

    left_step: str = Field(description="step_id of the left sub-query.")
    right_step: str = Field(description="step_id of the right sub-query.")
    key_column: str = Field(description="Entity column name common to both steps for overlap/order comparison.")


class CompositeQueryPlan(BaseModel):
    """Multi-step relational IR for compound questions requiring multiple independent or dependent sub-queries."""

    steps: List[NamedQueryStep] = Field(min_length=1, max_length=4)
    comparisons: List[RankComparisonSpec] = Field(default_factory=list)
    unanswerable_reason: Optional[str] = Field(
        default=None,
        description="Non-null ONLY if the question asks for columns/metrics missing from Dataset Catalog.",
    )
