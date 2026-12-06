import re
from typing import Any, Dict, Literal, Optional
from engines.decision_engine import DecisionEngine, decision_engine
from engines.llm_engine import llm_engine
from utils.logging_config import logger


_REPORTING_RE = re.compile(
    r"\b(?:relat[oó]rio(?:\s+executivo)?|resumo\s+executivo|executive\s+report|executive\s+summary|report|o\s+que\s+descobrimos)\b",
    re.IGNORECASE,
)
_LIBRARIAN_RE = re.compile(
    r"\b(?:how\s+to|como\s+fazer|documenta[cç][aã]o|documentation|import|polars\s+doc|what\s+is\s+the\s+council|como\s+funciona)\b",
    re.IGNORECASE,
)
_GENERAL_GREETING_RE = re.compile(
    r"^(?:oi|ol[aá]|hello|hi|hey|bom\s+dia|boa\s+tarde|boa\s+noite|obrigad[oa]|thanks?|thank\s+you|tudo\s+bem)[\s!?.]*$",
    re.IGNORECASE,
)
_CHART_RE = re.compile(
    r"\b(?:gr[aá]ficos?|plot(?:ar|e)?|charts?|graphs?|visualiz\w*|histograma?s?|"
    r"boxplot|box\s*plot|diagrama\s+de\s+caixa|heatmap|heat\s+map|mapa\s+de\s+calor|"
    r"scatter|dispers[aã]o|pizza|pie|rosca|donut|doughnut|barras?|bar\s+chart|"
    r"line\s+chart|area\s+chart|gr[aá]fico\s+de\s+[aá]rea|empilhad\w*|agrupad\w*)\b",
    re.IGNORECASE,
)
_ANALYST_RE = re.compile(
    r"\b(?:total|soma|sum|m[eé]dia|media|avg|mean|mediana|median|count|contagem|quantos|quantas|"
    r"maior|menor|top|bottom|agrup\w*|group|por\s+categoria|por\s+cidade|por\s+status|por\s+loja|por\s+m[eê]s|"
    r"qual|quais|correla[cç][aã]o|corr|outlier\w*|percentil|quantile|vari[aâ]n?cia|lucro|vendas|faturamento|"
    r"desconto|frete|dataset|dados|data|linhas|registros|rows|columns|colunas|diferen[cç]a|list|liste|mostre|show)\b",
    re.IGNORECASE,
)


class RouterAgent:
    """Word-boundary deterministic router with LLM fallback for ambiguous queries."""

    def __init__(self, llm_client=None, decision_eng: Optional[DecisionEngine] = None):
        self.llm = llm_client or llm_engine.get_llm()
        self.decision_engine = decision_eng or decision_engine

    async def route(
        self, message: str, context: Dict[str, Any] | None = None
    ) -> Literal["analyst", "general", "librarian", "designer", "reporting"]:
        text = (message or "").strip()
        if not text:
            return "general"

        # Priority 1: Executive reporting & RAG documentation before generic analytics
        if _REPORTING_RE.search(text):
            return "reporting"
        if _LIBRARIAN_RE.search(text):
            return "librarian"
        if _GENERAL_GREETING_RE.match(text):
            return "general"

        # Priority 2: Visualization vs Tabular Analysis
        if _CHART_RE.search(text):
            return "designer"
        if _ANALYST_RE.search(text):
            return "analyst"

        # Priority 3: CPU System-1 DecisionEngine (THX-01), then fast LLM fallback
        thx_choice = self.decision_engine.route_intent(text)
        if thx_choice in ("reporting", "librarian", "designer", "analyst", "general"):
            return thx_choice  # type: ignore[return-value]

        prompt = (
            "Classify the user request into EXACTLY ONE word from: "
            "analyst, designer, librarian, reporting, general.\n"
            "- analyst: analyzing uploaded data, statistics, aggregations, filtering\n"
            "- designer: creating charts, graphs, plots\n"
            "- librarian: how-to programming or system documentation questions\n"
            "- reporting: executive summary of prior findings\n"
            "- general: greetings or casual chat\n\n"
            f'User Request: "{text}"\n'
            "Reply with ONE WORD ONLY:"
        )
        try:
            resp = await self.llm.ainvoke(prompt, temperature=0.0, max_tokens=16, enable_thinking=False)
            intent = resp.content.strip().lower()
            for candidate in ("reporting", "librarian", "designer", "analyst", "general"):
                if re.search(rf"\b{candidate}\b", intent):
                    return candidate
            return "general"
        except Exception as exc:
            logger.warning(f"Router fallback error: {exc}")
            return "general"
