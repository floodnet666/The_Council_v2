import os
from typing import Dict, Optional, Tuple
from engines.llm_engine import llm_engine
from engines.memory_engine import memory_engine
from utils.language_utils import detect_language, get_localized_text
from utils.logging_config import logger


class LibrarianAgent:
    def __init__(self, llm_client=None):
        self.llm = llm_client or llm_engine.get_llm()
        self.memory_engine = memory_engine
        self._ingested_files: Dict[str, Tuple[int, int]] = {}

    async def run(self, message: str, active_file: Optional[str] = None, language: Optional[str] = None) -> str:
        eff_lang = language or detect_language(message)
        if active_file and os.path.exists(active_file):
            ext = os.path.splitext(active_file)[1].lower()
            if ext in (".pdf", ".txt", ".md"):
                stat = os.stat(active_file)
                sig = (stat.st_mtime_ns, stat.st_size)
                if self._ingested_files.get(active_file) != sig:
                    ingest_msg = self.memory_engine.ingest_file(active_file)
                    if ingest_msg.startswith("Ingested"):
                        self._ingested_files[active_file] = sig

        results = self.memory_engine.search(message, k=3)
        if not results:
            return get_localized_text(eff_lang, "librarian_empty")

        context = "\n".join(f"- {r}" for r in results)
        prompt = f"Context:\n{context}\n\nUser Query: {message}"
        try:
            resp = await self.llm.ainvoke(
                prompt,
                system_prompt=get_localized_text(eff_lang, "librarian_system"),
                temperature=0.1,
                enable_thinking=False,
            )
            return f"LIBRARIAN_RESPONSE:\n{resp.content}"
        except Exception as exc:
            logger.warning(f"[LibrarianAgent] LLM fallback: {exc}")
            return f"LIBRARIAN_RESPONSE:\nFound in Archives:\n{context}"
