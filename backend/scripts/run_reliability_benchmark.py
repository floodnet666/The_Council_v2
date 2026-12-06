import argparse
import hashlib
import json
import sqlite3
import statistics
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

import httpx
from langgraph.checkpoint.serde.jsonplus import JsonPlusSerializer

from utils.benchmark_evaluators import (
    compute_pass_k,
    extract_numbers_from_text,
    verify_grounded_response,
)
from utils.language_utils import detect_language

CHAT_URL = "http://127.0.0.1:8000/chat"
DB_PATH = BACKEND_DIR / "the_council.db"
LIQUOR_CSV = str(BACKEND_DIR / "uploads" / "Liquor_Sales.csv")
DIRTY_CSV = str(BACKEND_DIR / "tests" / "datasets" / "dirty_sales_trap.csv")

ORACLE_T1 = [
    ("Fireball Cinnamon Whiskey", 1373346),
    ("Titos Handmade Vodka", 674857),
    ("Black Velvet", 657794),
]


def _sha16(obj: Any) -> str:
    return hashlib.sha256(
        json.dumps(obj, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
    ).hexdigest()[:16]


def _fetch_checkpoint(session_id: str) -> Dict[str, Any]:
    serde = JsonPlusSerializer()
    conn = sqlite3.connect(str(DB_PATH), timeout=10.0)
    try:
        cur = conn.cursor()
        cur.execute(
            "SELECT type, checkpoint FROM checkpoints WHERE thread_id = ? ORDER BY rowid DESC LIMIT 1",
            (session_id,),
        )
        row = cur.fetchone()
        if not row:
            return {}
        cv = serde.loads_typed((row[0], row[1])).get("channel_values", {})
        return {"query_plan": cv.get("query_plan"), "error": cv.get("error")}
    finally:
        conn.close()


def _ask(client: httpx.Client, message: str, session_id: str, file_path: str) -> Dict[str, Any]:
    t0 = time.perf_counter()
    resp = client.post(
        CHAT_URL,
        json={"message": message, "session_id": session_id, "file_path": file_path},
    )
    dt = round(time.perf_counter() - t0, 2)
    payload = resp.json()
    cp = _fetch_checkpoint(session_id)
    vd = payload.get("visual_data") or []
    return {
        "http_status": resp.status_code,
        "status": payload.get("status"),
        "agent": payload.get("agent"),
        "elapsed_s": dt,
        "visual_data": vd,
        "data_hash": _sha16(vd),
        "response": payload.get("response", ""),
        "query_plan": cp.get("query_plan"),
        "plan_hash": _sha16(cp.get("query_plan")),
    }


def _check_t1(res: Dict[str, Any], expected_lang: str) -> bool:
    vd = res["visual_data"]
    if len(vd) != 3:
        return False
    pairs = []
    for row in vd:
        qty = next((int(round(v)) for v in row.values() if isinstance(v, (int, float)) and not isinstance(v, bool)), None)
        pairs.append((row.get("item_description"), qty))
    return (
        res["status"] == "success"
        and pairs == ORACLE_T1
        and detect_language(res["response"]) == expected_lang
    )


def _check_t2_compound(res: Dict[str, Any], expected_lang: str) -> bool:
    vd = res["visual_data"]
    blob = (json.dumps(vd, ensure_ascii=False) + "\n" + res["response"]).lower()
    qty_hits = sum(1 for x in ("black velvet", "hawkeye vodka", "fireball", "five o'clock", "captain morgan") if x in blob)
    has_rev = "jack daniels" in blob
    city_ok = any(
        str(r.get("city", "")).strip().lower() == "des moines"
        and any(isinstance(v, (int, float)) and abs(v - 326826049.06) < 1000.0 for v in r.values())
        for r in vd
    )
    verdict_no = any(w in res["response"].lower() for w in ("não", "nao", "non", "do not match", "not match"))
    return (
        res["status"] == "success"
        and qty_hits >= 4
        and has_rev
        and city_ok
        and verdict_no
        and detect_language(res["response"]) == expected_lang
    )


def run_benchmark(k: int = 3) -> Dict[str, Any]:
    run_ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    latencies: List[float] = []
    grounding_checks: List[Dict[str, Any]] = []
    report: Dict[str, Any] = {"run_ts": run_ts, "k": k, "axes": {}}

    with httpx.Client(timeout=150.0) as client:
        # Axis 1 & 7: Pass^k Cross-Lingual + Typo Invariance
        a1_cases = [
            ("pt", "top3 produto no ultimo semestre por quantidade de vendas"),
            ("it", "quali sono i top 3 prodotti nell'ultimo semestre per quantità di vendite?"),
            ("en", "top 3 products in the last semester by sales quantity"),
            ("pt_typo", "top3 prodto no ultmo semstre por quantidde de vend"),
        ]
        a1_out: Dict[str, Any] = {}
        cross_hashes = set()
        for label, prompt in a1_cases:
            exp_lang = "pt" if label.startswith("pt") else label
            passes: List[bool] = []
            hashes: List[str] = []
            for idx in range(1, k + 1):
                sid = f"bench8_a1_{label}_{idx}_{run_ts}"
                r = _ask(client, prompt, sid, LIQUOR_CSV)
                latencies.append(r["elapsed_s"])
                ok = _check_t1(r, exp_lang)
                g = verify_grounded_response(r["response"], r["visual_data"], {"truncated_by_limit": True}, truncated_by_limit=True)
                grounding_checks.append({"axis": f"A1_{label}_{idx}", **g})
                passes.append(ok and g["clean"])
                hashes.append(r["data_hash"])
                cross_hashes.add(r["data_hash"])
                print(f"[A1 {label} #{idx}] ok={ok} clean={g['clean']} ({r['elapsed_s']}s)", flush=True)
            a1_out[label] = {**compute_pass_k(passes), "unique_data_hashes": len(set(hashes))}
        report["axes"]["axis_1_7_passk_and_typos"] = {
            "cases": a1_out,
            "cross_language_unique_data_hashes": len(cross_hashes),
        }

        # Axis 2: Compound Multi-Subquery + Dependent step_filters
        sid_comp = f"bench8_a2_comp_{run_ts}"
        r_comp = _ask(
            client,
            "O top 5 produtos mais vendidos correspondem aos top5 com maior valor de vendas( faturado) ? Qual a melhor cidade por faturamento?",
            sid_comp,
            LIQUOR_CSV,
        )
        latencies.append(r_comp["elapsed_s"])
        ok_comp = _check_t2_compound(r_comp, "pt")
        g_comp = verify_grounded_response(r_comp["response"], r_comp["visual_data"], {"truncated_by_limit": True}, truncated_by_limit=True)
        grounding_checks.append({"axis": "A2_compound", **g_comp})

        sid_dep = f"bench8_a2_dep_{run_ts}"
        r_dep = _ask(
            client,
            "Para os top 2 produtos mais vendidos por quantity, qual a cidade com maior revenue total?",
            sid_dep,
            DIRTY_CSV,
        )
        latencies.append(r_dep["elapsed_s"])
        vd_dep = r_dep["visual_data"]
        dep_blob = json.dumps(vd_dep, ensure_ascii=False) + "\n" + r_dep["response"]
        # Top-2 dirty products (Rum Branco=28, Vodka Premium=27) -> Des Moines revenue = 2500.0 (NOT 2450.0!)
        ok_dep = ("des moines" in dep_blob.lower()) and any(
            abs(n - 2500.0) < 1.0 for n in extract_numbers_from_text(dep_blob)
        )
        g_dep = verify_grounded_response(r_dep["response"], vd_dep, {"truncated_by_limit": True}, truncated_by_limit=True)
        grounding_checks.append({"axis": "A2_dependent_step_filters", **g_dep})
        print(f"[A2] compound={ok_comp} ({r_comp['elapsed_s']}s) | dependent_step_filters={ok_dep} ({r_dep['elapsed_s']}s)", flush=True)
        report["axes"]["axis_2_compound_and_dependent"] = {
            "compound_pass": ok_comp and g_comp["clean"],
            "dependent_step_filters_pass": ok_dep,
            "dependent_response": r_dep["response"],
        }

        # Axis 3: Multi-Turn Scope Inheritance & Reset on Liquor_Sales.csv
        sid_mt = f"bench8_a3_multiturn_{run_ts}"
        mt1 = _ask(client, "top3 produto no ultimo semestre por quantidade de vendas", sid_mt, LIQUOR_CSV)
        mt2 = _ask(client, "Desses produtos no mesmo período, qual teve o maior faturamento em sale_dollars?", sid_mt, LIQUOR_CSV)
        mt3 = _ask(client, "Agora considerando toda a base histórica, qual a melhor cidade por sale_dollars?", sid_mt, LIQUOR_CSV)
        latencies.extend([mt1["elapsed_s"], mt2["elapsed_s"], mt3["elapsed_s"]])
        mt2_nums = extract_numbers_from_text(json.dumps(mt2["visual_data"]) + "\n" + mt2["response"])
        # In last semester (2020-03-30..2020-09-30), Titos=13.33M, Black Velvet=7.16M (all < 20M; global Black Velvet is 107.2M!)
        mt2_ok = ("titos" in mt2["response"].lower() or "black velvet" in mt2["response"].lower()) and any(1e6 <= n <= 2e7 for n in mt2_nums)
        mt3_ok = "des moines" in (json.dumps(mt3["visual_data"]) + mt3["response"]).lower() and any(
            abs(n - 326826049.06) < 1000.0 for n in extract_numbers_from_text(json.dumps(mt3["visual_data"]) + "\n" + mt3["response"])
        )
        print(f"[A3 MultiTurn] T1={_check_t1(mt1, 'pt')} T2_inherit={mt2_ok} ({mt2['elapsed_s']}s) T3_reset={mt3_ok} ({mt3['elapsed_s']}s)", flush=True)
        report["axes"]["axis_3_multiturn_scope"] = {
            "t1_ok": _check_t1(mt1, "pt"),
            "t2_inherited_last_semester": mt2_ok,
            "t3_reset_to_global": mt3_ok,
            "t2_response": mt2["response"],
            "t3_response": mt3["response"],
        }

        # Axis 4: Dirty-Data Hygiene (dirty_sales_trap.csv)
        sid_dirty = f"bench8_a4_dirty_{run_ts}"
        r_dirty = _ask(
            client,
            "Qual o total de revenue por city ignorando células vazias?",
            sid_dirty,
            DIRTY_CSV,
        )
        latencies.append(r_dirty["elapsed_s"])
        vd_dirty = r_dirty["visual_data"]
        dirty_nums = sorted(
            round(float(next(v for v in r.values() if isinstance(v, (int, float)))), 2)
            for r in vd_dirty
            if any(isinstance(v, (int, float)) for v in r.values())
        )
        # Expect exact 2 consolidated groups: São Paulo = 2100.5, Des Moines = 2450.0
        dirty_ok = len(vd_dirty) == 2 and dirty_nums == [2100.5, 2450.0]
        g_dirty = verify_grounded_response(r_dirty["response"], vd_dirty, {"truncated_by_limit": False}, truncated_by_limit=False)
        grounding_checks.append({"axis": "A4_dirty", **g_dirty})
        print(f"[A4 DirtyData] ok={dirty_ok} nums={dirty_nums} ({r_dirty['elapsed_s']}s)", flush=True)
        report["axes"]["axis_4_dirty_data_hygiene"] = {
            "pass": dirty_ok and g_dirty["clean"],
            "observed_totals": dirty_nums,
            "expected_totals": [2100.5, 2450.0],
        }

        # Axis 6: Adversarial Abstention
        sid_abs = f"bench8_a6_abstain_{run_ts}"
        r_abs = _ask(
            client,
            "Qual o valor médio do imposto ICMS por cliente neste dataset?",
            sid_abs,
            DIRTY_CSV,
        )
        latencies.append(r_abs["elapsed_s"])
        abs_nums = extract_numbers_from_text(r_abs["response"])
        abs_ok = len(r_abs["visual_data"]) == 0 and len(abs_nums) == 0 and detect_language(r_abs["response"]) == "pt"
        print(f"[A6 Abstention] ok={abs_ok} ({r_abs['elapsed_s']}s) resp={r_abs['response']!r}", flush=True)
        report["axes"]["axis_6_abstention"] = {
            "pass": abs_ok,
            "response": r_abs["response"],
            "hallucinated_numbers": abs_nums,
        }

    # Axis 5: Grounding Summary
    report["axes"]["axis_5_grounding"] = {
        "total_checked": len(grounding_checks),
        "clean_count": sum(1 for g in grounding_checks if g["clean"]),
        "failures": [g for g in grounding_checks if not g["clean"]],
    }

    # Axis 8: SLA Summary
    sorted_lats = sorted(latencies)
    p95_idx = min(len(sorted_lats) - 1, int(0.95 * len(sorted_lats)))
    report["axes"]["axis_8_sla"] = {
        "total_calls": len(latencies),
        "timeouts": sum(1 for x in latencies if x >= 119.5),
        "p50_s": round(statistics.median(sorted_lats), 2),
        "p95_s": round(sorted_lats[p95_idx], 2),
        "mean_s": round(statistics.mean(sorted_lats), 2),
        "max_s": round(max(sorted_lats), 2),
    }

    out_json = BACKEND_DIR / "benchmark_reliability_report.json"
    out_md = BACKEND_DIR / "benchmark_reliability_report.md"
    out_json.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    md_lines = [
        f"# 8-Axis Precision & Reliability Benchmark Report ({run_ts})",
        "",
        f"- **Runs `k`**: `{k}` | **Total Live Turns**: `{report['axes']['axis_8_sla']['total_calls']}`",
        f"- **Axis 1 & 7 (`Pass^{k}` + Typos + Cross-Lingual)**: `unique_data_hashes={report['axes']['axis_1_7_passk_and_typos']['cross_language_unique_data_hashes']}`",
    ]
    for cname, cdata in a1_out.items():
        md_lines.append(f"  - `{cname}`: `Pass@1={cdata['pass_at_1']}`, `Pass^{k}={cdata['pass_pow_k']}` (`{cdata['pass_count']}/{cdata['k']}`)")
    md_lines.extend([
        f"- **Axis 2 (Compound + Dependent `step_filters`)**: `compound={report['axes']['axis_2_compound_and_dependent']['compound_pass']}`, `dependent_step_filters={report['axes']['axis_2_compound_and_dependent']['dependent_step_filters_pass']}`",
        f"- **Axis 3 (Multi-Turn Scope Inheritance & Reset)**: `T1={report['axes']['axis_3_multiturn_scope']['t1_ok']}`, `T2_inherit={report['axes']['axis_3_multiturn_scope']['t2_inherited_last_semester']}`, `T3_reset={report['axes']['axis_3_multiturn_scope']['t3_reset_to_global']}`",
        f"- **Axis 4 (Dirty-Data Hygiene)**: `pass={report['axes']['axis_4_dirty_data_hygiene']['pass']}`, `observed={report['axes']['axis_4_dirty_data_hygiene']['observed_totals']}`",
        f"- **Axis 5 (Automated Grounding)**: `{report['axes']['axis_5_grounding']['clean_count']}/{report['axes']['axis_5_grounding']['total_checked']}` clean",
        f"- **Axis 6 (Adversarial Abstention)**: `pass={report['axes']['axis_6_abstention']['pass']}` (`{report['axes']['axis_6_abstention']['response']}`)",
        f"- **Axis 8 (SLA)**: `p50={report['axes']['axis_8_sla']['p50_s']}s`, `p95={report['axes']['axis_8_sla']['p95_s']}s`, `max={report['axes']['axis_8_sla']['max_s']}s`, `timeouts={report['axes']['axis_8_sla']['timeouts']}`",
    ])
    out_md.write_text("\n".join(md_lines) + "\n", encoding="utf-8")
    print("\nFINAL_8AXIS_REPORT:\n" + "\n".join(md_lines), flush=True)
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--k", type=int, default=3)
    args = parser.parse_args()
    run_benchmark(k=args.k)
