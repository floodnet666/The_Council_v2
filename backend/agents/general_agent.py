from engines.llm_engine import llm_engine
from utils.language_utils import detect_language, get_localized_text
from utils.logging_config import logger


class GeneralAgent:
    def __init__(self, llm_client=None):
        self.llm = llm_client or llm_engine.get_llm()

    async def run(self, message: str, language: str = "") -> str:
        eff_lang = language or detect_language(message)
        try:
            resp = await self.llm.ainvoke(
                message,
                system_prompt=get_localized_text(eff_lang, "general_system"),
                temperature=0.2,
                max_tokens=256,
                enable_thinking=False,
            )
            return resp.content
        except Exception as exc:
            logger.warning(f"[GeneralAgent] fallback: {exc}")
            return "I am the General Assistant. How can I help?"
