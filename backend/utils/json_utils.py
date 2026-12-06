import json
import math
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any


def sanitize_for_json(obj: Any) -> Any:
    """Recursively convert non-JSON-compliant Python/Polars/NumPy values into RFC-8259 JSON primitives."""
    if obj is None or isinstance(obj, (bool, str, int)):
        return obj
    if isinstance(obj, float):
        return None if (math.isnan(obj) or math.isinf(obj)) else obj
    if isinstance(obj, Decimal):
        if not obj.is_finite():
            return None
        return float(obj)
    if isinstance(obj, (datetime, date, time)):
        return obj.isoformat()
    if isinstance(obj, timedelta):
        return obj.total_seconds()
    if isinstance(obj, bytes):
        return obj.decode("utf-8", errors="replace")
    if isinstance(obj, dict):
        return {str(k): sanitize_for_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple, set)):
        return [sanitize_for_json(v) for v in obj]
    # Duck-type NumPy / Polars scalars and arrays without hard import cost
    if hasattr(obj, "tolist") and callable(obj.tolist):
        return sanitize_for_json(obj.tolist())
    if hasattr(obj, "item") and callable(obj.item):
        return sanitize_for_json(obj.item())
    return str(obj)


class TheCouncilJSONEncoder(json.JSONEncoder):
    """Custom JSON encoder that handles date, datetime, time, Decimal, and NumPy types."""

    def default(self, obj: Any) -> Any:
        sanitized = sanitize_for_json(obj)
        if sanitized is not obj:
            return sanitized
        return super().default(obj)


def safe_json_dumps(obj: Any, **kwargs: Any) -> str:
    """Safely serialize an object to strict RFC-8259 JSON (no NaN/Infinity)."""
    sanitized = sanitize_for_json(obj)
    kwargs.setdefault("cls", TheCouncilJSONEncoder)
    kwargs.setdefault("ensure_ascii", False)
    kwargs.setdefault("allow_nan", False)
    return json.dumps(sanitized, **kwargs)
