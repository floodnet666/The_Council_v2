from typing import Any, List, Optional
import polars as pl

from engines.artifact_store import artifact_store
from engines.data_engine import DataEngine
from engines.llm_engine import llm_engine
from utils.json_utils import safe_json_dumps
from utils.language_utils import detect_language, get_localized_text
from utils.logging_config import logger


class ReportingAgent:
    """
    Reporting Agent - Generates executive summaries from verified ArtifactStore
    results (with actual sample rows and dossiers) and session history.
    """

    def __init__(self, data_engine: DataEngine, llm_client=None):
        self.llm = llm_client or llm_engine.get_llm()
        self.data_engine = data_engine

    def _profile_dataset(self, active_file: Optional[str] = None) -> str:
        if active_file and (self.data_engine.df is None or self.data_engine.metadata.get("original_source") != active_file):
            self.data_engine.load_data(active_file)
        if self.data_engine.df is None:
            return "No dataset loaded."

        lines = []
        try:
            schema = self.data_engine.df.collect_schema()
            lines.append(f"Columns: {', '.join(schema.names())}")
            summary = self.data_engine.get_summary()
            lines.append(f"Row count: {summary.get('row_count')}")
            date_cols = [c for c, t in schema.items() if t in (pl.Date, pl.Datetime)]
            if date_cols:
                lines.append(f"Temporal columns: {', '.join(date_cols)}")
        except Exception as e:
            lines.append(f"Profile error: {e}")
        return "\n".join(lines)

    async def generate_executive_report(
        self,
        messages: Optional[List[Any]] = None,
        active_file: Optional[str] = None,
        language: Optional[str] = None,
    ) -> str:
        """Generate a grounded executive report from ArtifactStore findings and dataset profile."""
        eff_lang = language or (detect_language(str(messages[-1].content)) if messages else "en")
        profile_txt = self._profile_dataset(active_file)
        artifacts = artifact_store.snapshot()
        results = artifacts.get("results", [])

        if not results:
            return get_localized_text(eff_lang, "no_report_yet")

        findings_blocks = []
        for res in results[-5:]:
            sample_slice = (res.get("sample") or [])[:10]
            dossier = (res.get("meta") or {}).get("dossier", {})
            findings_blocks.append(
                f"- Query: {res.get('title')} ({res.get('rows')} rows)\n"
                f"  Sample: {safe_json_dumps(sample_slice)}\n"
                f"  Stats: {safe_json_dumps(dossier)}"
            )

        sys_prompt = get_localized_text(eff_lang, "reporting_instruction")
        prompt = (
            f"DATASET PROFILE:\n{profile_txt}\n\n"
            f"VERIFIED FINDINGS:\n{chr(10).join(findings_blocks)}\n\n"
            "Cite exact numbers from the findings and highlight 3 key conclusions and actionable next steps."
        )

        try:
            resp = await self.llm.ainvoke(
                prompt,
                system_prompt=sys_prompt,
                temperature=0.1,
                max_tokens=768,
                enable_thinking=False,
            )
            return resp.content
        except Exception as e:
            logger.error(f"[ReportingAgent Error] {e}")
            return f"Erro ao gerar relatório: {e}"
