from typing import Annotated, Any, Dict, List, Optional, TypedDict
from langchain_core.messages import BaseMessage, SystemMessage


def manage_messages(left: List[BaseMessage], right: List[BaseMessage]) -> List[BaseMessage]:
    """Reducer for messages: preserves SystemMessage at index 0 (if present) and caps history at 20."""
    all_msgs = left + right
    if len(all_msgs) > 20:
        if isinstance(all_msgs[0], SystemMessage):
            return [all_msgs[0]] + all_msgs[-19:]
        return all_msgs[-20:]
    return all_msgs


class AgentState(TypedDict):
    messages: Annotated[List[BaseMessage], manage_messages]
    language: str
    dataset_schema: Dict[str, Any]
    active_file: str
    next_node: str
    metadata: Dict[str, Any]
    raw_data_context: Optional[List[Dict[str, Any]]]
    visual_schema: Optional[Dict[str, Any]]
    wants_chart: Optional[bool]
    query_plan: Optional[Dict[str, Any]]
    last_turn_summary: Optional[Dict[str, Any]]
    reflection_retries: int
    error: Optional[str]
