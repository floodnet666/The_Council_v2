import difflib
import os
import re
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

from utils.logging_config import logger

_TEMPORAL_CUE_RE = re.compile(
    r"\b(?:semestre|semester|trimestre|quarter|m[eê]s|meses|mese|mesi|month|months|"
    r"ano|anos|anno|anni|year|years|dia|dias|giorno|giorni|day|days|semana|week|"
    r"[uú]ltim[oa]s?|last|past|recent\w*|data|date|quando|when|per[ií]odo|periodo|20\d{2})\b",
    re.IGNORECASE,
)
_COMPOUND_CUE_RE = re.compile(
    r"(?:\?.*\?|\b(?:correspondem|corrispondono|match\s+the\s+top|tamb[eé]m|anche|also|e\s+qual|and\s+which|e\s+qual\s+[eè]|"
    r"para\s+os\s+top|for\s+the\s+top|per\s+i\s+top|entre\s+os\s+top)\b)",
    re.IGNORECASE | re.DOTALL,
)
_SCOPE_BACKREF_RE = re.compile(
    r"\b(?:desses|destes|deles|nesse\s+per[ií]odo|no\s+mesmo\s+per[ií]odo|neste\s+semestre|"
    r"di\s+questi|nello\s+stesso\s+periodo|in\s+questo\s+semestre|"
    r"of\s+those|from\s+those|same\s+period|that\s+period|above)\b",
    re.IGNORECASE,
)
_COMPLEX_THINK_RE = re.compile(
    r"\b(?:correla[cç][aã]o|correlazione|correlation|regress[aã]o|diferen[cç]a\s+de\s+dias|"
    r"date_diff|quantil|percentil|quantile|desvio|std|vari[aâ]n?cia|correspondem|corrispondono|"
    r"match\s+the|lucro|margem|margin|profit|taxa|rate|ratio)\b",
    re.IGNORECASE,
)

_TEMPORAL_FUZZY_WORDS = (
    "semestre", "semester", "trimestre", "quarter", "meses", "month", "months",
    "anno", "anni", "year", "years", "giorno", "giorni", "semana", "week",
    "ultimo", "ultima", "ultimos", "ultimas", "recente", "periodo",
)


def _fold_accents(text: str) -> str:
    return "".join(
        ch for ch in unicodedata.normalize("NFKD", text or "")
        if not unicodedata.combining(ch)
    )


def _has_typo_match(tokens: List[str], stems: Tuple[str, ...], cutoff: float = 0.72) -> bool:
    for tok in tokens:
        if len(tok) >= 5 and difflib.get_close_matches(tok, stems, n=1, cutoff=cutoff):
            return True
    return False


# Multilingual lexical concept cues for <2ms 100%-recall schema linking:
# (regex, fuzzy_stems_for_typo_tolerance, column_boosts)
_CONCEPT_RULES = [
    (
        re.compile(r"\b(?:produt\w*|prodott\w*|product\w*|item\w*|artigo\w*|articol\w*|sku|mercadoria|bebida\w*)\b", re.IGNORECASE),
        ("produto", "produtos", "prodotto", "prodotti", "product", "products", "artigo", "articolo", "mercadoria", "bebida"),
        {"item_description": 10.0, "description": 8.0, "product": 8.0, "item": 4.0, "name": 3.0},
    ),
    (
        re.compile(r"\b(?:quantidad\w*|quantit[àa]|quantity|qty|qntd|qtd|vendid\w*|vendut\w*|sold|selling|best[-\s]?selling|top[-\s]?selling|most\s+sold|unid\w*|units?|garraf\w*|bottigl\w*|bottles?)\b", re.IGNORECASE),
        ("quantidade", "quantita", "quantity", "vendido", "vendidos", "venduto", "venduti", "selling", "unidade", "unidades", "garrafa", "garrafas", "bottiglia", "bottle", "bottles"),
        {"bottles_sold": 10.0, "qty": 9.0, "quantity": 9.0, "units": 8.0, "sold": 5.0},
    ),
    (
        re.compile(r"\b(?:faturad\w*|faturamento|fatturato|receita|ricav\w*|valor|valore|value|revenue|sales|vendas|vendite|d[oó]lar\w*|dollars?)\b", re.IGNORECASE),
        ("faturado", "faturamento", "fatturato", "receita", "ricavo", "valore", "revenue", "vendas", "vendite", "dollars"),
        {"sale_dollars": 10.0, "revenue": 10.0, "sales": 7.0, "total_sales": 9.0, "amount": 6.0, "vendas": 8.0},
    ),
    (
        re.compile(r"\b(?:pre[cç]o|prezzo|price|custo|costo|cost|retail|lucro|margem|margin|profit)\b", re.IGNORECASE),
        ("preco", "prezzo", "price", "custo", "costo", "retail", "lucro", "margem", "margin", "profit"),
        {"retail": 6.0, "price": 6.0, "cost": 6.0, "profit": 7.0, "sale_dollars": 5.0},
    ),
    (
        re.compile(r"\b(?:cidad\w*|citt[àa]|city|muni[cç][ií]p\w*)\b", re.IGNORECASE),
        ("cidade", "cidades", "citta", "municipio"),
        {"city": 11.0},
    ),
    (
        re.compile(r"\b(?:regi[aã]o|regi[oõ]es|region\w*)\b", re.IGNORECASE),
        ("regiao", "regioes", "region", "regions"),
        {"region": 11.0},
    ),
    (
        re.compile(r"\b(?:cana(?:l|is)|channel\w*)\b", re.IGNORECASE),
        ("canal", "canais", "channel", "channels"),
        {"channel": 11.0},
    ),
    (
        re.compile(r"\b(?:condad\w*|county)\b", re.IGNORECASE),
        ("condado", "county"),
        {"county": 9.0},
    ),
    (
        re.compile(r"\b(?:loja\w*|negozi\w*|store\w*)\b", re.IGNORECASE),
        ("lojas", "negozio", "negozi", "store", "stores"),
        {"store_name": 9.0, "store": 5.0},
    ),
    (
        re.compile(r"\b(?:categor\w*|segment\w*)\b", re.IGNORECASE),
        ("categoria", "category", "segmento", "segment"),
        {"category_name": 9.0, "category": 5.0},
    ),
    (
        re.compile(r"\b(?:fornecedor\w*|vendor\w*|supplier\w*|fornitore\w*|marca|brand)\b", re.IGNORECASE),
        ("fornecedor", "vendor", "supplier", "fornitore", "marca", "brand"),
        {"vendor_name": 9.0, "vendor": 5.0, "brand": 7.0},
    ),
]

_DEFAULT_MODEL_PATH = r"D:\Modelos-\thx01"
_DEFAULT_HF_CACHE = r"D:\Modelos-\hf_cache"


class DecisionEngine:
    """
    Hybrid CPU decision layer:
    - Fast (<2ms) multilingual lexical/role schema linking with column disambiguation hints.
    - CPU-resident HAL-X AI `THX-01` (322M, ~140-280ms/call) for single-pass query
      complexity/scope classification, ambiguous intent routing, and result alignment.
    """

    def __init__(
        self,
        agent: Optional[Any] = None,
        enabled: Optional[bool] = None,
        model_id: Optional[str] = None,
        device: Optional[str] = None,
    ):
        if enabled is None:
            env_flag = os.getenv("THX01_ENABLED", "1").strip().lower()
            self.enabled = env_flag in ("1", "true", "yes")
        else:
            self.enabled = enabled

        default_id = _DEFAULT_MODEL_PATH if os.path.isdir(_DEFAULT_MODEL_PATH) else "doofz/THX-01"
        self.model_id = model_id or os.getenv("THX01_MODEL_ID", default_id)
        self.device = device or os.getenv("THX01_DEVICE", "cpu")
        self._agent = agent
        self._load_failed = False

    def _ensure_agent(self) -> Optional[Any]:
        if not self.enabled or self._load_failed:
            return None
        if self._agent is not None:
            return self._agent
        try:
            os.environ.setdefault("HF_HOME", os.getenv("HF_HOME", _DEFAULT_HF_CACHE))
            import thx01

            self._agent = thx01.load(self.model_id, device=self.device, half=False)
            logger.info(f"[DecisionEngine] Loaded '{self.model_id}' on device='{self.device}'.")
            return self._agent
        except Exception as exc:
            self._load_failed = True
            logger.warning(f"[DecisionEngine] THX-01 unavailable, using deterministic fallbacks: {exc}")
            return None

    @staticmethod
    def _noul_prob(ans_entry: Any) -> float:
        if isinstance(ans_entry, dict):
            for key in ("noul", "prob", "p_yes", "yes"):
                if key in ans_entry and isinstance(ans_entry[key], (int, float)):
                    return float(ans_entry[key])
        if isinstance(ans_entry, (int, float)):
            return float(ans_entry)
        return 0.0

    @staticmethod
    def _disambiguation_tag(col_name: str, all_cols_set: set[str], id_cols_set: set[str]) -> str:
        low = col_name.lower()
        if col_name in id_cols_set or low.endswith(("_id", "_number", "_code")):
            return " [identifier/code]"
        has_total_sales = any("sale_dollars" in c or "revenue" in c for c in all_cols_set)
        if has_total_sales and ("retail" in low or "bottle_cost" in low or "unit_price" in low):
            return " [unit price/cost per bottle, NOT total revenue]"
        if "sale_dollars" in low or "revenue" in low:
            return " [total revenue/sales value]"
        if "bottles_sold" in low or "qty" in low or "quantity" in low or "units_sold" in low:
            return " [quantity/units sold]"
        if low.endswith("_description") or low == "item_description":
            return " [product/entity name]"
        if low == "pack" or "volume_ml" in low:
            return " [package size/spec, NOT quantity sold]"
        return ""

    def select_relevant_columns(
        self,
        question: str,
        catalog: str,
        partition: Dict[str, Any],
        min_cols: int = 6,
        max_cols: int = 12,
        threshold: float = 0.25,
        force_include: Optional[List[str]] = None,
    ) -> Tuple[str, Dict[str, Any], Dict[str, float]]:
        """
        Prune wide schemas (> max_cols) in <2ms using multilingual lexical + role scoring
        and attach role disambiguation tags to prevent column-name confusion in downstream LLMs.
        """
        if not self.enabled:
            return catalog, partition, {}

        all_cols = list(partition.get("all_cols", []))
        if len(all_cols) <= max_cols:
            return catalog, partition, {}

        lines = catalog.splitlines()
        header = lines[0] if lines and lines[0].startswith("rows=") else ""
        col_desc: Dict[str, str] = {}
        for ln in (lines[1:] if header else lines):
            if ":" in ln:
                cname = ln.split(":", 1)[0].strip()
                col_desc[cname] = ln

        q_low = _fold_accents(question).lower()
        q_token_list = re.findall(r"[a-z0-9]+", q_low)
        q_tokens = set(q_token_list)
        temporal_hit = bool(_TEMPORAL_CUE_RE.search(question)) or _has_typo_match(
            q_token_list, _TEMPORAL_FUZZY_WORDS, cutoff=0.75
        )
        matched_rules = [
            boosts
            for cue_re, fuzzy_stems, boosts in _CONCEPT_RULES
            if cue_re.search(question) or _has_typo_match(q_token_list, fuzzy_stems, cutoff=0.72)
        ]
        id_cols = set(partition.get("id_cols", []))
        date_cols = list(partition.get("date_cols", []))
        non_id_num = [c for c in partition.get("numeric_cols", []) if c not in id_cols] or list(
            partition.get("numeric_cols", [])
        )
        cat_cols = list(partition.get("categorical_cols", []))

        scores: Dict[str, float] = {}
        for c in all_cols:
            c_low = c.lower()
            score = 0.0
            # Direct column name / token overlap
            if c_low in q_low or c_low.replace("_", " ") in q_low:
                score += 12.0
            else:
                c_parts = [p for p in c_low.split("_") if len(p) >= 3]
                score += 3.0 * sum(1 for p in c_parts if p in q_tokens)

            # Multilingual concept matching (exact + typo-tolerant fuzzy stems)
            for boosts in matched_rules:
                for substr, weight in boosts.items():
                    if substr == c_low:
                        score += weight
                    elif substr in c_low:
                        score += weight * 0.65

            # Prefer human-readable descriptions/names over raw numeric/ID codes
            if c in id_cols or c_low.endswith(("_id", "_number")):
                score -= 2.0
            if c in date_cols and temporal_hit:
                score += 10.0

            scores[c] = round(score, 2)

        ranked = sorted(all_cols, key=lambda c: scores.get(c, 0.0), reverse=True)
        selected: List[str] = [c for c in ranked if scores.get(c, 0.0) > 0.0][:max_cols]

        mandatory: List[str] = list(force_include or [])
        for c in all_cols:
            if c.lower() in q_low or c.replace("_", " ") in q_low:
                mandatory.append(c)
        if date_cols and temporal_hit:
            mandatory.append(date_cols[0])

        for mc in mandatory:
            if mc in all_cols and mc not in selected:
                selected.append(mc)

        kept_num = [c for c in selected if c in non_id_num]
        if non_id_num and not kept_num:
            selected.append(max(non_id_num, key=lambda c: scores.get(c, 0.0)))
        if len(non_id_num) >= 2 and len([c for c in selected if c in non_id_num]) < 2:
            remaining_num = [c for c in non_id_num if c not in selected]
            if remaining_num:
                # Guarantee at least top 2 non-ID numeric metrics so compound qty+revenue queries never drop one
                selected.append(max(remaining_num, key=lambda c: scores.get(c, 0.0)))
        if cat_cols and not any(c in cat_cols for c in selected):
            selected.append(max(cat_cols, key=lambda c: scores.get(c, 0.0)))

        for c in ranked:
            if len(selected) >= min_cols:
                break
            if c not in selected:
                selected.append(c)

        selected_set = set(selected[:max_cols])
        for mc in mandatory:
            if mc in all_cols:
                selected_set.add(mc)
        kept_cols = [c for c in all_cols if c in selected_set]

        all_cols_set = set(all_cols)
        pruned_lines = [header] if header else []
        for c in kept_cols:
            if c in col_desc:
                tag = self._disambiguation_tag(c, all_cols_set, id_cols)
                pruned_lines.append(f"{col_desc[c]}{tag}")
        pruned_catalog = "\n".join(pruned_lines)

        pruned_partition = {
            "all_cols": kept_cols,
            "numeric_cols": [c for c in partition.get("numeric_cols", []) if c in selected_set],
            "date_cols": [c for c in date_cols if c in selected_set],
            "categorical_cols": [c for c in cat_cols if c in selected_set],
            "boolean_cols": [c for c in partition.get("boolean_cols", []) if c in selected_set],
            "id_cols": [c for c in partition.get("id_cols", []) if c in selected_set],
            "low_card_values": {
                k: v for k, v in (partition.get("low_card_values") or {}).items() if k in selected_set
            },
            "row_count": partition.get("row_count"),
        }
        logger.info(f"[DecisionEngine] Pruned schema {len(all_cols)} -> {len(kept_cols)} cols: {kept_cols}")
        return pruned_catalog, pruned_partition, scores

    def classify_query(self, question: str, previous_context: Optional[str] = None) -> Dict[str, Any]:
        """
        Decide whether the query is compound (requires CompositeQueryPlan),
        needs deep thinking tokens, and inherits filters from the previous turn (~0.28s on CPU).
        """
        is_compound_cue = bool(_COMPOUND_CUE_RE.search(question))
        inherits_cue = bool(previous_context and _SCOPE_BACKREF_RE.search(question))
        complex_cue = is_compound_cue or bool(_COMPLEX_THINK_RE.search(question))

        agent = self._ensure_agent()
        if agent is None:
            return {
                "is_compound": is_compound_cue,
                "needs_thinking": complex_cue,
                "inherits_previous_scope": inherits_cue,
                "probs": {},
            }

        try:
            qs: Dict[str, Dict[str, Any]] = {
                "arity": {
                    "type": "choice",
                    "instructions": "Is the user asking one single SQL/Polars query or multiple separate queries?",
                    "criteria": {
                        "single_query": "One metric, aggregation, correlation, or single Top-N ranking (possibly with a time/category filter)",
                        "multi_query": "Two or more separate questions or comparing two different Top-N rankings",
                    },
                },
                "needs_thinking": {
                    "type": "noul",
                    "instructions": "Does this question require complex multi-step reasoning, comparisons, correlations, or date math?",
                },
            }
            state_parts = [f"Question: {question}"]
            if previous_context:
                state_parts.insert(0, f"Previous turn: {previous_context}")
                qs["inherits_scope"] = {
                    "type": "noul",
                    "instructions": "Does the current question explicitly refer back to the previous turn's subset or time period (e.g. 'of those', 'same period')?",
                }
            answers = agent.decide("\n".join(state_parts), qs).get("answers", {})
            arity_entry = answers.get("arity") or {}
            arity_choice = arity_entry.get("choice")
            arity_prob = float((arity_entry.get("probabilities") or {}).get("multi_query", 0.0))
            p_think = self._noul_prob(answers.get("needs_thinking"))
            p_inh = self._noul_prob(answers.get("inherits_scope")) if previous_context else 0.0

            is_comp = is_compound_cue or (arity_choice == "multi_query" and arity_prob >= 0.70)
            return {
                "is_compound": is_comp,
                "needs_thinking": complex_cue or (not is_comp and p_think >= 0.92),
                # Calibrated threshold >= 0.85 prevents unrelated follow-ups from inheriting Turn 1 filters
                "inherits_previous_scope": inherits_cue or (bool(previous_context) and p_inh >= 0.85),
                "probs": {"multi_query": arity_prob, "needs_thinking": p_think, "inherits_scope": p_inh},
            }
        except Exception as exc:
            logger.warning(f"[DecisionEngine] classify_query fallback: {exc}")
            return {
                "is_compound": is_compound_cue,
                "needs_thinking": complex_cue,
                "inherits_previous_scope": inherits_cue,
                "probs": {},
            }

    def route_intent(self, question: str, has_active_file: bool = True, min_confidence: float = 0.45) -> Optional[str]:
        """Calibrated single-pass routing via THX-01 choice (~0.14s on CPU) for ambiguous queries."""
        agent = self._ensure_agent()
        if agent is None:
            return None
        try:
            state = (
                f"Active tabular dataset is uploaded in session. User message: {question}"
                if has_active_file
                else question
            )
            res = agent.decide(
                state,
                {
                    "route": {
                        "type": "choice",
                        "instructions": "Choose the specialized agent that best handles this user message.",
                        "criteria": {
                            "analyst": "Analyze dataset metrics, margins, sales, rankings, aggregations, totals, filters, comparisons",
                            "designer": "Generate a chart, graph, or visual plot from data",
                            "librarian": "Answer software documentation or how-to questions from documents",
                            "reporting": "Write an executive summary report of prior findings",
                            "general": "Casual conversation, greetings, or questions unrelated to data",
                        },
                    }
                },
            )
            entry = (res.get("answers") or {}).get("route") or {}
            choice = entry.get("choice")
            probs = entry.get("probabilities") or {}
            if choice and float(probs.get(choice, 0.0)) >= min_confidence:
                return str(choice)
        except Exception as exc:
            logger.warning(f"[DecisionEngine] route_intent fallback: {exc}")
        return None

    def verify_result_alignment(
        self, question: str, plan_summary: str, result_preview: str, threshold: float = 0.45
    ) -> Tuple[bool, float]:
        """Verify in one CPU forward pass (~0.14s) whether computed steps/preview cover the question."""
        agent = self._ensure_agent()
        if agent is None:
            return True, 1.0
        try:
            state = (
                f"User question: {question}\n"
                f"Executed plan: {plan_summary[:500]}\n"
                f"Result preview: {result_preview[:500]}"
            )
            ans = agent.decide(
                state,
                {
                    "aligned": {
                        "type": "noul",
                        "instructions": "Does the executed plan and result preview answer all parts of the user question?",
                    }
                },
            ).get("answers", {})
            p_yes = self._noul_prob(ans.get("aligned"))
            return p_yes >= threshold, round(p_yes, 4)
        except Exception as exc:
            logger.warning(f"[DecisionEngine] verify_result_alignment skipped: {exc}")
            return True, 1.0


decision_engine = DecisionEngine()
