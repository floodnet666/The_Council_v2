import re
import statistics
from typing import Any, Dict, List, Optional

_NUM_TOKEN_RE = re.compile(r"(?<![a-zA-Z0-9_])[-+]?(?:\d{1,3}(?:[.,]\d{3})+|\d+)(?:[.,]\d+)?(?![a-zA-Z0-9_])")
_PCT_TOKEN_RE = re.compile(r"100(?:\.0+|,0+)?\s*%")
_NEGATION_PREFIX_RE = re.compile(
    r"\b(?:não|nao|non|not|no|never|jamais|nunca|mai|nem|neither)\b",
    re.IGNORECASE,
)
_PERIOD_CLAIM_RE = re.compile(
    r"\b(?:dataset|per[ií]odo|periodo|period|base|total|vendas|vendite|sales|volume|dataset\s+total)\b",
    re.IGNORECASE,
)


def _parse_locale_number(raw: str) -> Optional[float]:
    s = raw.strip()
    if not s:
        return None
    has_dot = "." in s
    has_comma = "," in s
    try:
        if has_dot and has_comma:
            if s.rfind(",") > s.rfind("."):
                # EU/PT/IT format: 326.826.049,06
                return float(s.replace(".", "").replace(",", "."))
            # EN/US format: 326,826,049.06
            return float(s.replace(",", ""))
        if has_dot:
            parts = s.lstrip("+-").split(".")
            if len(parts) >= 2 and all(len(p) == 3 for p in parts[1:]):
                return float(s.replace(".", ""))
            return float(s)
        if has_comma:
            parts = s.lstrip("+-").split(",")
            if len(parts) >= 2 and all(len(p) == 3 for p in parts[1:]):
                return float(s.replace(",", ""))
            return float(s.replace(",", "."))
        return float(s)
    except ValueError:
        return None


def extract_numbers_from_text(text: str) -> List[float]:
    """Extract numeric magnitudes cleanly across PT/IT/EN decimal and thousands formats."""
    nums: List[float] = []
    for m in _NUM_TOKEN_RE.finditer(text or ""):
        val = _parse_locale_number(m.group(0))
        if val is not None:
            nums.append(val)
    return nums


def _collect_reference_numbers(obj: Any, out: List[float]) -> None:
    if isinstance(obj, bool):
        return
    if isinstance(obj, (int, float)):
        out.append(float(obj))
    elif isinstance(obj, dict):
        for v in obj.values():
            _collect_reference_numbers(v, out)
    elif isinstance(obj, (list, tuple)):
        for item in obj:
            _collect_reference_numbers(item, out)


def verify_grounded_response(
    response_text: str,
    visual_data: Optional[List[Dict[str, Any]]],
    dossier: Optional[Dict[str, Any]],
    *,
    truncated_by_limit: Optional[bool] = None,
    rel_tol: float = 0.015,
) -> Dict[str, Any]:
    """
    Verify numeric grounding and semantic cleanliness of an analyst response:
    - Every significant quantitative figure (>= 10, excluding small rank/window integers & years)
      must match a figure in visual_data or dossier.
    - Detects spurious_risk jargon leakage when no correlation is present.
    - Detects unnegated '100% of dataset/period' fallacies when truncated_by_limit is True.
    """
    text = response_text or ""
    dossier_dict = dossier or {}
    if truncated_by_limit is None:
        truncated_by_limit = bool(dossier_dict.get("truncated_by_limit", False))

    ref_nums: List[float] = []
    _collect_reference_numbers(visual_data or [], ref_nums)
    _collect_reference_numbers(dossier_dict, ref_nums)
    # Include derived row_count and top-k sums / share percentages computed from visible rows
    if visual_data:
        ref_nums.append(float(len(visual_data)))
        num_cols: Dict[str, List[float]] = {}
        for row in visual_data:
            for k, v in row.items():
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    num_cols.setdefault(k, []).append(float(v))
        for vals in num_cols.values():
            s = sum(vals)
            ref_nums.append(s)
            if vals:
                mn = min(vals)
                mx = max(vals)
                ref_nums.extend([
                    statistics.mean(vals),
                    statistics.median(vals),
                    mn,
                    mx,
                    mx - mn,
                ])
            if s > 0:
                for v in vals:
                    ref_nums.append(v / s * 100.0)

    extracted = extract_numbers_from_text(text)
    ungrounded: List[float] = []
    for num in extracted:
        abs_n = abs(num)
        # Allow small structural integers (ranks, counts < 20), 100 (percent), and calendar years (1900..2100)
        if abs_n < 20.0 or abs_n == 100.0 or (1900.0 <= abs_n <= 2100.0 and abs_n.is_integer()):
            continue
        matched = any(
            abs(abs_n - abs(ref)) <= max(1e-2, abs(ref) * rel_tol)
            for ref in ref_nums
        )
        if not matched:
            ungrounded.append(num)

    has_corr = "correlation" in dossier_dict or any(
        isinstance(sd, dict) and "correlation" in sd
        for sd in (dossier_dict.get("step_dossiers") or {}).values()
    )
    spurious_risk_leak = ("spurious_risk" in text.lower()) and (not has_corr)

    unnegated_100pct_fallacy = False
    if truncated_by_limit:
        for m in _PCT_TOKEN_RE.finditer(text):
            ctx_before = text[max(0, m.start() - 55) : m.start()]
            ctx_after = text[m.end() : min(len(text), m.end() + 45)]
            if _PERIOD_CLAIM_RE.search(ctx_after) or _PERIOD_CLAIM_RE.search(ctx_before[-25:]):
                if not _NEGATION_PREFIX_RE.search(ctx_before):
                    unnegated_100pct_fallacy = True
                    break

    return {
        "grounded": len(ungrounded) == 0,
        "ungrounded_numbers": ungrounded,
        "spurious_risk_leak": spurious_risk_leak,
        "unnegated_100pct_fallacy": unnegated_100pct_fallacy,
        "clean": (len(ungrounded) == 0) and (not spurious_risk_leak) and (not unnegated_100pct_fallacy),
    }


def compute_pass_k(results: List[bool]) -> Dict[str, Any]:
    k = len(results)
    if k == 0:
        return {"k": 0, "pass_at_1": False, "pass_pow_k": False, "pass_count": 0, "pass_rate": 0.0}
    cnt = sum(1 for r in results if r)
    return {
        "k": k,
        "pass_at_1": bool(results[0]),
        "pass_pow_k": cnt == k,
        "pass_count": cnt,
        "pass_rate": round(cnt / k, 4),
    }
