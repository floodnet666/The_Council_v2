from typing import Any, Dict, List, Optional
import polars as pl
from langchain_core.messages import AIMessage

from engines.chart_mapper import map_plan_to_chart_schema, sort_dataframe_for_chart
from engines.data_engine import DataEngine
from engines.llm_engine import llm_engine
from schemas.operations import ChartSchema
from schemas.query_plan import QueryPlan
from utils.json_utils import safe_json_dumps
from utils.language_utils import detect_language, format_chart_description, get_localized_text
from utils.logging_config import logger


class DesignerAgent:
    def __init__(self, data_engine: DataEngine, viz_engine: Any = None, llm_client=None):
        self.llm = llm_client or llm_engine.get_llm()
        self.data_engine = data_engine
        self.viz_engine = viz_engine

    async def run(
        self,
        message: str,
        active_file: Optional[str] = None,
        aggregated_data: Optional[List[Dict[str, Any]]] = None,
        query_plan_dict: Optional[Dict[str, Any]] = None,
        existing_visual_schema: Optional[Dict[str, Any]] = None,
        language: Optional[str] = None,
    ) -> Dict[str, Any]:
        eff_lang = language or detect_language(message)
        if not active_file:
            return {
                "messages": [AIMessage(content=get_localized_text(eff_lang, "no_active_file_designer"), name="designer")]
            }

        if self.data_engine.df is None or self.data_engine.metadata.get("original_source") != active_file:
            if not self.data_engine.load_data(active_file):
                return {
                    "messages": [AIMessage(content=f"Could not load data from {active_file}.", name="designer")]
                }

        try:
            capped_data = aggregated_data[:1000] if aggregated_data else None

            # Fast deterministic path: zero extra LLM calls when Analyst already produced QueryPlan + data
            if existing_visual_schema and capped_data:
                cols = set(capped_data[0].keys())
                ctype = existing_visual_schema.get("chart_type")
                x_ok = existing_visual_schema.get("x_axis") in cols
                y_axis = existing_visual_schema.get("y_axis")
                y_ok = (y_axis is None and ctype == "histogram") or (y_axis in cols)
                c_axis = existing_visual_schema.get("color_by")
                c_ok = (c_axis is None) or (c_axis in cols)
                z_axis = existing_visual_schema.get("z_axis")
                z_ok = (z_axis is None) or (z_axis in cols)
                if x_ok and y_ok and c_ok and z_ok:
                    desc = format_chart_description(
                        eff_lang,
                        ctype,
                        z_axis or y_axis or existing_visual_schema["x_axis"],
                        existing_visual_schema["x_axis"],
                    )
                    return {
                        "messages": [AIMessage(content=desc, name="designer")],
                        "visual_schema": existing_visual_schema,
                        "raw_data_context": capped_data,
                    }

            if capped_data:
                df_for_chart = pl.DataFrame(capped_data)
                plan = QueryPlan.model_validate(query_plan_dict) if query_plan_dict else None
                mapped = map_plan_to_chart_schema(plan, df_for_chart, message)
                if mapped:
                    sorted_df = sort_dataframe_for_chart(df_for_chart, mapped)
                    out_data = sorted_df.to_dicts() if sorted_df is not df_for_chart else capped_data
                    desc = format_chart_description(
                        eff_lang,
                        mapped["chart_type"],
                        mapped.get("z_axis") or mapped.get("y_axis") or mapped["x_axis"],
                        mapped["x_axis"],
                    )
                    return {
                        "messages": [AIMessage(content=desc, name="designer")],
                        "visual_schema": mapped,
                        "raw_data_context": out_data,
                    }
                sample_data = capped_data[:3]
                available_columns = list(capped_data[0].keys())
            else:
                sample_data = self.data_engine.df.head(3).collect(engine="streaming").to_dicts()
                available_columns = self.data_engine.df.collect_schema().names()

            schema = ChartSchema.model_json_schema()
            if available_columns:
                schema["properties"]["x_axis"]["enum"] = available_columns
                schema["properties"]["y_axis"]["enum"] = available_columns

            prompt = (
                "Map the visualization request to ChartSchema JSON using ONLY columns from Available Columns.\n"
                f"Available Columns: {available_columns}\n"
                f"Sample Rows: {safe_json_dumps(sample_data)}\n"
                f'Request: "{message}"'
            )
            res = await self.llm.generate_structured(
                prompt=prompt,
                schema_cls=ChartSchema,
                json_schema=schema,
                enable_thinking=False,
                temperature=0.0,
            )
            if res.parsed is None:
                return {
                    "messages": [AIMessage(content=get_localized_text(eff_lang, "chart_map_error"), name="designer")]
                }

            chart_cfg = res.parsed.model_dump()
            x_bad = chart_cfg["x_axis"] not in available_columns
            y_bad = chart_cfg.get("y_axis") is not None and chart_cfg["y_axis"] not in available_columns
            if x_bad or y_bad:
                return {
                    "messages": [AIMessage(content=get_localized_text(eff_lang, "chart_cols_missing"), name="designer")]
                }

            desc = format_chart_description(
                eff_lang,
                chart_cfg["chart_type"],
                chart_cfg.get("z_axis") or chart_cfg.get("y_axis") or chart_cfg["x_axis"],
                chart_cfg["x_axis"],
            )
            out: Dict[str, Any] = {
                "messages": [AIMessage(content=desc, name="designer")],
                "visual_schema": chart_cfg,
            }
            if capped_data is not None:
                out["raw_data_context"] = capped_data
            return out
        except Exception as exc:
            logger.error(f"[DesignerAgent Error] {exc}")
            return {
                "messages": [AIMessage(content=f"I encountered an error while designing your chart: {exc}", name="designer")]
            }
