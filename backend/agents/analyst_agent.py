"""
Analyst Agent - Typed Relational IR + Pure Polars Compiler + Deterministic Statistical Dossier.
"""
import os
import re
from typing import Any, Dict, Optional
from langchain_core.messages import AIMessage

from engines.artifact_store import artifact_store
from engines.chart_mapper import map_plan_to_chart_schema, sort_dataframe_for_chart
from engines.data_engine import DataEngine
from engines.decision_engine import DecisionEngine, decision_engine
from engines.grammar_builder import (
    build_composite_json_schema,
    build_dataset_gbnf,
    build_dataset_json_schema,
)
from engines.llm_engine import LlamaCppClient, StructuredLLMResult, llm_engine
from engines.polars_compiler import PolarsCompiler
from engines.stats_dossier import compute_statistical_dossier
from schemas.query_plan import CompositeQueryPlan, QueryPlan
from utils.json_utils import safe_json_dumps
from utils.language_utils import (
    build_analyst_verbalization_prompts,
    detect_language,
    get_localized_text,
)
from utils.logging_config import logger


_IR_SYSTEM_PROMPT = (
    "You are a deterministic Polars QueryPlan IR compiler. "
    "Translate the user's analytical question into a single valid QueryPlan JSON object using ONLY exact columns from Dataset Catalog.\n"
    "STRICT RULES:\n"
    "1. NEVER invent column names. Use exact snake_case names from Dataset Catalog.\n"
    "2. Leave derived_columns=[], filters=[], group_by=[], having=[], select_columns=[] EMPTY unless the question explicitly asks for them.\n"
    "3. When aggregations is non-empty, ALWAYS set select_columns=[]. Only use select_columns for raw row previews.\n"
    "4. Only add derived_columns (named 'calc_1', 'calc_2', 'calc_3') when an arithmetic formula (a - b, a * b, a / b) or date difference (date_diff_days) is explicitly requested.\n"
    "5. For net profit (a - b - c): calc_1 = sub(a, b), calc_2 = sub(calc_1, c).\n"
    "6. For pending/missing values: filter op='is_null'. To exclude/ignore blank, empty, or null values on a column (e.g. 'ignorando células vazias / sem vazios / ignoring empty/null'), ALWAYS add filter op='is_not_null' on that column. For date_diff_days(left=end_date, right=start_date): it computes (left - right), so put the LATER date in 'left' and EARLIER date in 'right' for positive days, and filter op='is_not_null' on nullable end dates.\n"
    "7. For exact entity/status/city matches (e.g. city='DES MOINES'), use filter op='eq'. Use op='contains_ci' ONLY for partial substring searches (e.g. contém 'Vodka').\n"
    "8. For row counts: op='count', column='*'. For distinct/unique counts (quantos diferentes/únicos), ALWAYS use op='n_unique' on that column (NOT 'count'). NEVER sum ID columns.\n"
    "9. For Pearson correlation between two columns: use op='corr', column='<col_a>', column_b='<col_b>', alias='corr_val' (with select_columns=[]).\n"
    "10. For 'top N', 'ranking', 'most sold', 'mais vendidos', 'più venduti', 'highest/lowest', or grouped metrics ('por/by/per <dimension>'): "
    "ALWAYS set group_by (entity column), aggregations (e.g. sum/count/mean), sort_by (descending=true on the aggregation alias), and limit=N. "
    "NEVER leave aggregations=[] and group_by=[] for a ranking, top-N, total, or average question.\n"
    "11. For relative time windows anchored to the latest date in the dataset ('last semester / último semestre / ultimo semestre' = 6 months; "
    "'last quarter / último trimestre' = 3 months; 'last year / último ano / ultimo anno' = 12 months; 'last N days / últimos N dias' = N days), "
    "ALWAYS use filter op='last_n_months' (e.g. value=6) or op='last_n_days' (e.g. value=30) on the Date column instead of hardcoding static dates.\n\n"
    "EXAMPLES (adapt column names strictly to the active Dataset Catalog):\n"
    'Ex1 ("Total sales amount?"): {"aggregations":[{"op":"sum","column":"sale_dollars","alias":"total_sales"}],"group_by":[],"filters":[],"derived_columns":[],"having":[],"select_columns":[],"distinct":false,"sort_by":[],"limit":null,"chart_override":null}\n'
    'Ex2 ("Top 5 cities by revenue where category contains vodka?"): {"aggregations":[{"op":"sum","column":"revenue","alias":"total"}],"group_by":["city"],"filters":[{"column":"category","op":"contains_ci","value":"vodka"}],"derived_columns":[],"having":[],"select_columns":[],"distinct":false,"sort_by":[{"column":"total","descending":true}],"limit":5,"chart_override":null}\n'
    'Ex3 ("Average days between order_date and delivery_date?"): {"aggregations":[{"op":"mean","column":"calc_1","alias":"avg_days"}],"group_by":[],"filters":[{"column":"delivery_date","op":"is_not_null"}],"derived_columns":[{"name":"calc_1","op":"date_diff_days","left":"delivery_date","right":"order_date"}],"having":[],"select_columns":[],"distinct":false,"sort_by":[],"limit":null,"chart_override":null}\n'
    'Ex4 ("Pearson correlation between col_a and col_b?"): {"aggregations":[{"op":"corr","column":"col_a","column_b":"col_b","alias":"corr_val"}],"group_by":[],"filters":[],"derived_columns":[],"having":[],"select_columns":[],"distinct":false,"sort_by":[],"limit":null,"chart_override":null}\n'
    'Ex5 ("Top 3 products in the last semester by sales quantity?"): {"aggregations":[{"op":"sum","column":"bottles_sold","alias":"total_bottles"}],"group_by":["item_description"],"filters":[{"column":"date","op":"last_n_months","value":6}],"derived_columns":[],"having":[],"select_columns":[],"distinct":false,"sort_by":[{"column":"total_bottles","descending":true}],"limit":3,"chart_override":null}\n'
    "12. ABSTENTION RULE: If the user asks about a metric, tax, or entity column that does NOT exist in Dataset Catalog and cannot be derived arithmetically from existing columns, do NOT substitute an unrelated column — set aggregations=[], group_by=[], and explain what is missing in 'unanswerable_reason'.\n"
    "13. CHART SHAPES (set 'chart_override' when a specific chart type is requested):\n"
    "   - histogram: NEVER aggregate! select_columns=['<numeric_col>'], aggregations=[], group_by=[], chart_override='histogram'.\n"
    "   - box (boxplot): NEVER aggregate or group_by even when asked 'por <col>'! select_columns=['<category_col>', '<numeric_col>'], aggregations=[], group_by=[], chart_override='box'.\n"
    "   - scatter (dispersão): select_columns=['<num_x>', '<num_y>'], aggregations=[], group_by=[], chart_override='scatter'.\n"
    "   - grouped_bar / stacked_bar / heatmap: group_by=['<dim1>', '<dim2>'], aggregations=[...], select_columns=[], chart_override='<type>'.\n"
    "   - line / area (time series): group_by by date or year_month (use existing 'mes_ano' or derive year_month via date_part), aggregations=[...], sort_by ascending on the time column, chart_override='line' or 'area'.\n"
    "   - horizontal_bar / bar / pie / donut: group_by=['<dim>'], aggregations=[...], sort_by descending on metric, chart_override='<type>'."
)


_COMPOSITE_IR_SYSTEM_PROMPT = (
    "You are a deterministic Polars CompositeQueryPlan IR compiler.\n"
    "Decompose the compound analytical question into 1 to 4 independent or dependent named sub-queries ('steps') and optional 'comparisons' using ONLY exact columns from Dataset Catalog.\n"
    "STRICT RULES:\n"
    "1. NEVER invent column names. Each step must contain a valid 'step_id' (snake_case), short 'purpose', and a complete QueryPlan 'plan'.\n"
    "2. Whenever comparing two rankings (e.g. 'do top 5 by quantity match top 5 by revenue?'), create two separate steps (e.g. top5_qty and top5_rev) AND add a RankComparisonSpec in 'comparisons' with left_step, right_step, and key_column.\n"
    "3. Whenever another independent metric/dimension is asked in the same prompt (e.g. 'which is the best city by revenue?'), add a dedicated step (e.g. best_city, limit=1).\n"
    "4. Only apply temporal filters from [Previous Turn Context] if the current question explicitly refers back to that period/subset; otherwise query the whole dataset (filters=[]) or whatever period the current question states.\n"
    "5. ALWAYS set group_by, aggregations, sort_by, and limit on ranking/top-N steps; leave select_columns=[] when aggregations is non-empty.\n"
    "6. Case, whitespace, and Latin accent consolidation on group_by columns is enabled automatically.\n"
    "7. For relative time windows ('last semester / último semestre / ultimo semestre' = 6 months), ALWAYS use filter op='last_n_months' (e.g. value=6) on the Date column instead of static dates.\n"
    "8. DEPENDENT STEPS: When Step 2 asks for a breakdown/metric ONLY for the entities found in Step 1 (e.g. 'for the top 3 products, show best city by revenue'), set 'step_filters': [{'column': '<entity_col>', 'source_step': '<step1_id>', 'source_column': '<entity_col>'}] on Step 2.\n"
    "9. ABSTENTION: If any required concept/column does not exist and cannot be derived, set 'unanswerable_reason' cleanly.\n\n"
    "EXAMPLE:\n"
    'ExC1 ("Do top 5 best-selling products match top 5 by revenue? Best city by revenue?"): '
    '{"steps":['
    '{"step_id":"top5_qty","purpose":"Top 5 products by quantity","plan":{"aggregations":[{"op":"sum","column":"bottles_sold","alias":"total_bottles"}],"group_by":["item_description"],"filters":[],"derived_columns":[],"having":[],"select_columns":[],"distinct":false,"sort_by":[{"column":"total_bottles","descending":true}],"limit":5,"chart_override":null}},'
    '{"step_id":"top5_rev","purpose":"Top 5 products by revenue","plan":{"aggregations":[{"op":"sum","column":"sale_dollars","alias":"total_sales"}],"group_by":["item_description"],"filters":[],"derived_columns":[],"having":[],"select_columns":[],"distinct":false,"sort_by":[{"column":"total_sales","descending":true}],"limit":5,"chart_override":null}},'
    '{"step_id":"best_city","purpose":"Best city by total revenue","plan":{"aggregations":[{"op":"sum","column":"sale_dollars","alias":"total_sales"}],"group_by":["city"],"filters":[],"derived_columns":[],"having":[],"select_columns":[],"distinct":false,"sort_by":[{"column":"total_sales","descending":true}],"limit":1,"chart_override":null}}'
    '],"comparisons":[{"left_step":"top5_qty","right_step":"top5_rev","key_column":"item_description"}]}'
)


_RAW_PREVIEW_RE = re.compile(
    r"\b(?:amostra|sample|linhas|rows|righe|filas|raw|head|primeiras\s+\d+\s+linhas|first\s+\d+\s+rows)\b",
    re.IGNORECASE,
)
_TOP_N_RE = re.compile(r"\b(?:top|bottom|primeir[oa]s?|ultim[oa]s?|primi)\s*(\d+)\b", re.IGNORECASE)
_RANKING_RE = re.compile(
    r"\b(?:top\s*\d+|bottom\s*\d+|ranking|classifica|mais\s+vendid\w*|menos\s+vendid\w*|pi[ùu]\s+vendut\w*|"
    r"meno\s+vendut\w*|m[áa]s\s+vendid\w*|most\s+sold|best\s+selling|maior(?:es)?|menor(?:es)?|"
    r"miglior\w*|highest|lowest)\b",
    re.IGNORECASE,
)
_AGG_INTENT_RE = re.compile(
    r"\b(?:total|soma|somma|sum|m[ée]dia|average|avg|mean|mediana|median|quantos|quantas|quanti|quante|"
    r"how\s+many|contagem|count|quantidade\s+de\s+vend\w*|quantit[àa]\s+di\s+vendit\w*|"
    r"sales\s+quantity|faturamento|fatturato|revenue|lucro|receita)\b",
    re.IGNORECASE,
)
_REL_WINDOW_RE = re.compile(
    r"\b(?:[úu]ltim[oa]s?|last|past|recent\w*)\s*(?:semestre|semester|trimestre|quarter|ano|anno|year|m[êe]s|meses|mese|mesi|month|months|dias|giorni|days)\b",
    re.IGNORECASE,
)


def _detect_unaggregated_analytical_dump(message: str, plan: QueryPlan, row_count: int) -> Optional[str]:
    """
    Stage B guard: detect when an analytical/ranking query accidentally produced an
    unaggregated raw row dump instead of group_by + aggregations + sort_by + limit.
    """
    if _RAW_PREVIEW_RE.search(message):
        return None
    is_dist_chart = plan.chart_override in ("histogram", "box") or bool(
        re.search(r"\b(?:histograma?|boxplot|box\s*plot|diagrama\s+de\s+caixa)\b", message, re.IGNORECASE)
    )
    if is_dist_chart:
        if plan.aggregations or plan.group_by:
            return (
                "Distribution charts (boxplot / histogram) MUST return RAW unaggregated rows, NOT grouped averages or sums. "
                "Set aggregations=[], group_by=[], sort_by=[], and list the raw columns in select_columns "
                "(e.g. select_columns=['region', 'units_sold'] for boxplot or select_columns=['revenue'] for histogram)."
            )
        return None
    if plan.chart_override == "scatter" or re.search(
        r"\b(?:dispers[aã]o|scatter|distribui[cç][aã]o)\b",
        message,
        re.IGNORECASE,
    ):
        return None

    is_ranking = bool(_RANKING_RE.search(message))
    is_agg_intent = bool(_AGG_INTENT_RE.search(message))
    top_match = _TOP_N_RE.search(message)

    needs_repair = False
    reasons = []
    if (is_ranking or is_agg_intent) and not plan.aggregations and not plan.group_by:
        needs_repair = True
        reasons.append("Query asks for aggregated/ranked results, but aggregations=[] and group_by=[] returned raw rows.")
    elif is_ranking and not plan.aggregations and row_count > 20:
        needs_repair = True
        reasons.append(f"Ranking query without aggregations returned {row_count} rows.")
    elif top_match and plan.limit is None and row_count > int(top_match.group(1)):
        needs_repair = True
        reasons.append(f"Top-{top_match.group(1)} query omitted limit and returned {row_count} rows.")

    if not needs_repair:
        return None

    hint_parts = [
        " ".join(reasons),
        "You MUST specify group_by (entity column), aggregations (e.g. sum/count on sales metric), sort_by (descending=true on the alias), and limit=N (with select_columns=[]).",
    ]
    if top_match:
        hint_parts.append(f"Set limit={top_match.group(1)}.")
    if _REL_WINDOW_RE.search(message):
        hint_parts.append("For the relative time period (e.g. last semester = 6 months), use filter op='last_n_months' (e.g. value=6) on the Date column.")
    return " ".join(hint_parts)


def _env_enable_thinking() -> Optional[bool]:
    val = os.getenv("LLAMA_ENABLE_THINKING", "").strip().lower()
    if val in ("false", "0", "no"):
        return False
    if val in ("true", "1", "yes"):
        return True
    return None


def _env_use_gbnf() -> bool:
    return os.getenv("LLAMA_USE_GBNF", "0").strip().lower() in ("1", "true", "yes")


class AnalystAgent:
    def __init__(
        self,
        data_engine: DataEngine,
        llm_client: Optional[LlamaCppClient] = None,
        decision_engine_inst: Optional[DecisionEngine] = None,
        **kwargs,
    ):
        self.llm = llm_client or llm_engine.get_llm()
        self.data_engine = data_engine
        # Allow passing decision_engine= in tests seamlessly
        self.decision_engine = decision_engine_inst or kwargs.get("decision_engine") or decision_engine

    async def _structured_with_resilience(
        self,
        *,
        prompt: str,
        schema_cls: Any,
        system_prompt: str,
        json_schema: Dict[str, Any],
        grammar: Optional[str],
        eff_thinking: Optional[bool],
        struct_max_tokens: int,
        message: str,
        catalog: str,
    ) -> tuple[StructuredLLMResult, bool, float, Optional[float]]:
        """Execute structured generation with fail-fast on connect errors and non-thinking fallback on timeout."""
        llm_res = await self.llm.generate_structured(
            prompt=prompt,
            schema_cls=schema_cls,
            system_prompt=system_prompt,
            json_schema=json_schema,
            grammar=grammar,
            enable_thinking=eff_thinking,
            temperature=0.0,
            max_tokens=struct_max_tokens,
        )
        attempt1_valid = llm_res.parsed is not None
        total_elapsed = llm_res.elapsed_s
        decode_tps = llm_res.decode_tps

        if llm_res.parsed is not None:
            return llm_res, attempt1_valid, total_elapsed, decode_tps

        err_msg = str(llm_res.error or "")
        if err_msg.startswith("CONNECTION_ERROR:"):
            logger.error(f"[AnalystAgent] Fail-fast on LLM connection error: {err_msg}")
            return llm_res, attempt1_valid, total_elapsed, decode_tps

        if err_msg.startswith("TIMEOUT:"):
            if eff_thinking is True:
                logger.warning("[AnalystAgent] LLM timed out with thinking=True; retrying once with enable_thinking=False.")
                retry_res = await self.llm.generate_structured(
                    prompt=prompt,
                    schema_cls=schema_cls,
                    system_prompt=system_prompt,
                    json_schema=json_schema,
                    grammar=grammar,
                    enable_thinking=False,
                    temperature=0.0,
                    max_tokens=1536,
                )
                total_elapsed += retry_res.elapsed_s
                decode_tps = retry_res.decode_tps or decode_tps
                return retry_res, attempt1_valid, total_elapsed, decode_tps
            logger.warning(f"[AnalystAgent] Fail-fast on non-thinking LLM timeout: {err_msg}")
            return llm_res, attempt1_valid, total_elapsed, decode_tps

        repair_prompt = (
            f"Dataset Catalog:\n{catalog}\n\n"
            f'Original User Question: "{message}"\n'
            f"Your previous JSON failed validation: {err_msg}\n"
            "Fix the JSON using ONLY exact column names from the catalog."
        )
        repair_res = await self.llm.generate_structured(
            prompt=repair_prompt,
            schema_cls=schema_cls,
            system_prompt=system_prompt,
            json_schema=json_schema,
            grammar=grammar,
            enable_thinking=eff_thinking,
            temperature=0.0,
            max_tokens=struct_max_tokens,
        )
        total_elapsed += repair_res.elapsed_s
        decode_tps = repair_res.decode_tps or decode_tps
        return repair_res, attempt1_valid, total_elapsed, decode_tps

    async def plan_and_execute(
        self,
        message: str,
        active_file: str,
        use_gbnf: Optional[bool] = None,
        enable_thinking: Optional[bool] = None,
        previous_turn_summary: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Compile natural language question into QueryPlan/CompositeQueryPlan IR and execute in Polars."""
        if not self.data_engine.load_data(active_file):
            return {"error": f"Could not load data from {active_file}."}

        full_catalog = self.data_engine.get_compact_catalog()
        full_partition = self.data_engine.get_schema_partition()

        prev_ctx_text: Optional[str] = None
        prev_filter_cols: list[str] = []
        if previous_turn_summary:
            prev_ctx_text = safe_json_dumps(previous_turn_summary)
            for pf in previous_turn_summary.get("filters") or []:
                if isinstance(pf, dict) and pf.get("column"):
                    prev_filter_cols.append(str(pf["column"]))

        cls_info = self.decision_engine.classify_query(message, previous_context=prev_ctx_text)
        is_compound = bool(cls_info.get("is_compound"))
        inherits_scope = bool(previous_turn_summary and cls_info.get("inherits_previous_scope"))

        pruned_catalog, pruned_partition, col_scores = self.decision_engine.select_relevant_columns(
            message,
            full_catalog,
            full_partition,
            force_include=prev_filter_cols if inherits_scope else None,
        )

        env_think = _env_enable_thinking()
        if enable_thinking is not None:
            eff_thinking: Optional[bool] = enable_thinking
        elif env_think is False:
            eff_thinking = False
        else:
            # Avoid unnecessary slow thinking on simple single-step queries when DecisionEngine is confident
            if cls_info.get("probs"):
                eff_thinking = bool(cls_info.get("needs_thinking"))
            else:
                eff_thinking = env_think

        eff_gbnf = _env_use_gbnf() if use_gbnf is None else use_gbnf
        schema_cls: Any = CompositeQueryPlan if is_compound else QueryPlan
        sys_prompt = _COMPOSITE_IR_SYSTEM_PROMPT if is_compound else _IR_SYSTEM_PROMPT
        json_schema = (
            build_composite_json_schema(pruned_partition)
            if is_compound
            else build_dataset_json_schema(pruned_partition)
        )
        grammar = None if is_compound else (build_dataset_gbnf(pruned_partition) if (eff_gbnf and eff_thinking is False) else None)
        struct_max_tokens = 2048 if eff_thinking is True else 1536

        ctx_block = f"Previous Turn Context: {prev_ctx_text}\n\n" if (inherits_scope and prev_ctx_text) else ""
        target_label = "CompositeQueryPlan JSON" if is_compound else "QueryPlan JSON"
        prompt = (
            f"Dataset Catalog:\n{pruned_catalog}\n\n"
            f"{ctx_block}"
            f'User Question: "{message}"\n\n'
            f"Return the {target_label}."
        )

        llm_res, attempt1_valid, total_elapsed, decode_tps = await self._structured_with_resilience(
            prompt=prompt,
            schema_cls=schema_cls,
            system_prompt=sys_prompt,
            json_schema=json_schema,
            grammar=grammar,
            eff_thinking=eff_thinking,
            struct_max_tokens=struct_max_tokens,
            message=message,
            catalog=pruned_catalog,
        )

        if llm_res.parsed is None:
            return {
                "error": f"Could not parse {schema_cls.__name__} IR: {llm_res.error}",
                "attempt1_valid": attempt1_valid,
                "elapsed_s": total_elapsed,
                "decode_tps": decode_tps,
            }

        compiler = PolarsCompiler(self.data_engine.df, full_partition, self.data_engine.metadata)

        if is_compound:
            composite: CompositeQueryPlan = llm_res.parsed
            if getattr(composite, "unanswerable_reason", None):
                return {
                    "error": None,
                    "is_composite": True,
                    "unanswerable_reason": composite.unanswerable_reason,
                    "plan": composite,
                    "data": [],
                    "dataframe": None,
                    "columns": [],
                    "dossier": {"unanswerable": True, "reason": composite.unanswerable_reason},
                    "col_scores": col_scores,
                    "attempt1_valid": attempt1_valid,
                    "elapsed_s": total_elapsed,
                    "decode_tps": decode_tps,
                }
            exec_res = compiler.execute_composite(composite)

            alignment_issue: Optional[str] = None
            if not exec_res.get("error"):
                step_preview = {
                    sid: sres["data"][:5] for sid, sres in (exec_res.get("step_results") or {}).items()
                }
                empty_steps = [
                    sid for sid, sres in (exec_res.get("step_results") or {}).items() if not sres.get("data")
                ]
                has_comp_cue = bool(
                    re.search(r"\b(?:correspondem|corrispondono|match|compare|comparar|confront)\b", message, re.IGNORECASE)
                )
                if empty_steps:
                    alignment_issue = f"Sub-queries returned 0 rows: {empty_steps}."
                elif len(composite.steps) < 2:
                    alignment_issue = "Compound question decomposed into fewer than 2 steps; add separate steps for each sub-question."
                elif has_comp_cue and not composite.comparisons:
                    alignment_issue = "Comparison question omitted 'comparisons'; add RankComparisonSpec comparing the two steps."
                else:
                    # Structurally complete composite plans with >=2 non-empty steps need no extra THX-01 veto
                    aligned, p_align = (True, 1.0)
                    if len(composite.steps) < 2:
                        aligned, p_align = self.decision_engine.verify_result_alignment(
                            message,
                            composite.model_dump_json(),
                            safe_json_dumps({"steps": step_preview, "comparisons": exec_res.get("comparisons")}),
                        )
                    if not aligned:
                        alignment_issue = f"DecisionEngine alignment score low (p={p_align}). Ensure all sub-questions are covered as separate steps."

            if exec_res.get("error") or alignment_issue:
                issue = f"Execution/Semantic error: {exec_res['error']}" if exec_res.get("error") else str(alignment_issue)
                logger.warning(f"[AnalystAgent] Triggering 1 targeted Composite IR repair: {issue}")
                repair_prompt = (
                    f"Dataset Catalog:\n{pruned_catalog}\n\n"
                    f'Original User Question: "{message}"\n'
                    f"Previous CompositeQueryPlan: {composite.model_dump_json()}\n"
                    f"Diagnostic: {issue}\n"
                    "Return the corrected CompositeQueryPlan JSON."
                )
                repair_res = await self.llm.generate_structured(
                    prompt=repair_prompt,
                    schema_cls=CompositeQueryPlan,
                    system_prompt=_COMPOSITE_IR_SYSTEM_PROMPT,
                    json_schema=json_schema,
                    enable_thinking=False if eff_thinking is None else eff_thinking,
                    temperature=0.0,
                    max_tokens=struct_max_tokens,
                )
                total_elapsed += repair_res.elapsed_s
                if repair_res.parsed is not None:
                    repaired_exec = compiler.execute_composite(repair_res.parsed)
                    if not repaired_exec.get("error"):
                        composite = repair_res.parsed
                        exec_res = repaired_exec

            if exec_res.get("error"):
                return {
                    "error": exec_res["error"],
                    "plan": composite,
                    "attempt1_valid": attempt1_valid,
                    "elapsed_s": total_elapsed,
                    "decode_tps": decode_tps,
                }

            step_dossiers = {
                s.step_id: compute_statistical_dossier(exec_res["step_results"][s.step_id]["dataframe"], s.plan)
                for s in composite.steps
            }
            dossier = {
                "is_composite": True,
                "truncated_by_limit": any(d.get("truncated_by_limit") for d in step_dossiers.values()),
                "step_dossiers": step_dossiers,
                "comparisons": exec_res.get("comparisons", []),
            }
            return {
                "error": None,
                "is_composite": True,
                "plan": composite,
                "data": exec_res["data"],
                "dataframe": exec_res["dataframe"],
                "columns": exec_res["columns"],
                "step_results": exec_res["step_results"],
                "comparisons": exec_res.get("comparisons", []),
                "dossier": dossier,
                "col_scores": col_scores,
                "attempt1_valid": attempt1_valid,
                "elapsed_s": total_elapsed,
                "decode_tps": decode_tps,
            }

        plan: QueryPlan = llm_res.parsed
        if getattr(plan, "unanswerable_reason", None):
            return {
                "error": None,
                "is_composite": False,
                "unanswerable_reason": plan.unanswerable_reason,
                "plan": plan,
                "data": [],
                "dataframe": None,
                "columns": [],
                "dossier": {"unanswerable": True, "reason": plan.unanswerable_reason},
                "col_scores": col_scores,
                "attempt1_valid": attempt1_valid,
                "elapsed_s": total_elapsed,
                "decode_tps": decode_tps,
            }
        exec_res = compiler.execute(plan)

        # Stage A/B single targeted repair (preserving original user question)
        zero_diag = exec_res.get("zero_row_diagnostic")
        unagg_diag = (
            _detect_unaggregated_analytical_dump(message, plan, len(exec_res.get("data") or []))
            if not exec_res.get("error")
            else None
        )
        if exec_res.get("error") or zero_diag or unagg_diag:
            if exec_res.get("error"):
                issue = f"Execution/Semantic error: {exec_res['error']}"
            elif zero_diag:
                issue = (
                    f"Filter returned 0 rows on {zero_diag['offending_filter']}. "
                    f"Closest actual dataset values: {zero_diag['suggestions']}"
                )
            else:
                issue = str(unagg_diag)
            logger.warning(f"[AnalystAgent] Triggering 1 targeted IR repair: {issue}")
            repair_prompt = (
                f"Dataset Catalog:\n{pruned_catalog}\n\n"
                f'Original User Question: "{message}"\n'
                f"Previous QueryPlan: {plan.model_dump_json()}\n"
                f"Diagnostic: {issue}\n"
                "Return the corrected QueryPlan JSON."
            )
            repair_res = await self.llm.generate_structured(
                prompt=repair_prompt,
                schema_cls=QueryPlan,
                system_prompt=_IR_SYSTEM_PROMPT,
                json_schema=json_schema,
                grammar=grammar,
                enable_thinking=eff_thinking,
                temperature=0.0,
                max_tokens=struct_max_tokens,
            )
            total_elapsed += repair_res.elapsed_s
            if repair_res.parsed is not None:
                repaired_exec = compiler.execute(repair_res.parsed)
                if not repaired_exec.get("error"):
                    still_unagg = _detect_unaggregated_analytical_dump(
                        message, repair_res.parsed, len(repaired_exec.get("data") or [])
                    )
                    if exec_res.get("error") or not unagg_diag or not still_unagg:
                        plan = repair_res.parsed
                        exec_res = repaired_exec

        if exec_res.get("error"):
            return {
                "error": exec_res["error"],
                "plan": plan,
                "attempt1_valid": attempt1_valid,
                "elapsed_s": total_elapsed,
                "decode_tps": decode_tps,
            }

        dossier = compute_statistical_dossier(exec_res["dataframe"], plan)
        return {
            "error": None,
            "is_composite": False,
            "plan": plan,
            "data": exec_res["data"],
            "dataframe": exec_res["dataframe"],
            "columns": exec_res["columns"],
            "dossier": dossier,
            "col_scores": col_scores,
            "attempt1_valid": attempt1_valid,
            "elapsed_s": total_elapsed,
            "decode_tps": decode_tps,
        }

    async def run(
        self,
        message: str,
        active_file: Optional[str] = None,
        syntax_context: str = "",
        wants_chart: bool = False,
        supervisor_feedback: str = "",
        language: Optional[str] = None,
        previous_turn_summary: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        eff_lang = language or detect_language(message)
        if not active_file:
            return {
                "messages": [AIMessage(content=get_localized_text(eff_lang, "no_active_file_analyst"), name="analyst")],
                "raw_data_context": None,
                "visual_schema": None,
                "wants_chart": False,
                "error": "no_active_file",
                "next_node": "END",
            }

        effective_msg = message if not supervisor_feedback else f"{message}\n[Note: {supervisor_feedback}]"
        res = await self.plan_and_execute(
            effective_msg,
            active_file,
            previous_turn_summary=previous_turn_summary,
        )
        if res.get("error"):
            err_text = get_localized_text(eff_lang, "analysis_error", error=res["error"])
            return {
                "messages": [AIMessage(content=err_text, name="analyst")],
                "raw_data_context": None,
                "visual_schema": None,
                "wants_chart": False,
                "error": res["error"],
                "next_node": "END",
            }

        if res.get("unanswerable_reason"):
            abst_text = get_localized_text(eff_lang, "unanswerable_response", reason=res["unanswerable_reason"])
            return {
                "messages": [AIMessage(content=abst_text, name="analyst")],
                "raw_data_context": None,
                "query_plan": res["plan"].model_dump(),
                "visual_schema": None,
                "error": None,
                "next_node": "END",
            }

        visual_data = res["data"]
        dossier = res["dossier"]
        plan_obj = res["plan"]
        is_composite = bool(res.get("is_composite"))
        result_df = res["dataframe"]

        if is_composite:
            step_results = res.get("step_results") or {}
            preview_payload: Any = {
                "steps": {
                    sid: {
                        "columns": sres["columns"],
                        "rows": sres["data"][:10],
                    }
                    for sid, sres in step_results.items()
                },
                "comparisons": res.get("comparisons", []),
            }
            has_corr = any("correlation" in d for d in (dossier.get("step_dossiers") or {}).values())
            preview_count = len(visual_data)
            chart_plan = plan_obj.steps[0].plan if plan_obj.steps else QueryPlan()
            chart_df = step_results[plan_obj.steps[0].step_id]["dataframe"] if plan_obj.steps else result_df
            last_turn_summary = {
                "question": message[:160],
                "steps": [
                    {"step_id": s.step_id, "filters": [f.model_dump() for f in s.plan.filters], "group_by": s.plan.group_by}
                    for s in plan_obj.steps
                ],
            }
        else:
            preview_payload = visual_data[:20]
            has_corr = "correlation" in dossier
            preview_count = len(preview_payload)
            chart_plan = plan_obj
            chart_df = result_df
            last_turn_summary = {
                "question": message[:160],
                "filters": [f.model_dump() for f in plan_obj.filters],
                "group_by": plan_obj.group_by,
            }

        sys_prompt, user_prompt = build_analyst_verbalization_prompts(
            language=eff_lang,
            user_question=message,
            preview_rows_json=safe_json_dumps(preview_payload),
            preview_count=preview_count,
            total_count=len(visual_data),
            dossier_json=safe_json_dumps(dossier),
            has_correlation=has_corr,
            is_composite=is_composite,
        )
        try:
            llm_reply = await self.llm.ainvoke(
                user_prompt,
                system_prompt=sys_prompt,
                temperature=0.1,
                max_tokens=640 if is_composite else 512,
                enable_thinking=False,
            )
            summary_text = llm_reply.content.replace("{", "(").replace("}", ")").replace("```", "").strip()
        except Exception as exc:
            logger.warning(f"[AnalystAgent] Verbalization fallback: {exc}")
            summary_text = get_localized_text(eff_lang, "analysis_fallback", count=len(visual_data))

        visual_schema = map_plan_to_chart_schema(chart_plan, chart_df, message) if wants_chart else None
        if visual_schema and chart_df is not None and not is_composite:
            sorted_chart_df = sort_dataframe_for_chart(chart_df, visual_schema)
            if sorted_chart_df is not chart_df:
                visual_data = sorted_chart_df.to_dicts()

        # Populate ArtifactStore so ReportingAgent works reliably (P0-3 fix)
        artifact_store.record_schema(
            active_file,
            self.data_engine.metadata.get("technical_dtypes", {}),
            [d.name for d in chart_plan.derived_columns],
        )
        artifact_store.record_result(
            title=message[:80],
            data=visual_data,
            chart=visual_schema,
            meta={"dossier": dossier},
        )

        return {
            "messages": [AIMessage(content=summary_text, name="analyst")],
            "raw_data_context": visual_data[:1000],
            "query_plan": plan_obj.model_dump(),
            "last_turn_summary": last_turn_summary,
            "visual_schema": visual_schema,
            "error": None,
            "next_node": "reflection",
        }
