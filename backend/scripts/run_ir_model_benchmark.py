import argparse
import asyncio
import json
import math
import os
import subprocess
import sys
import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import httpx
import polars as pl

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from agents.analyst_agent import AnalystAgent
from engines.data_engine import DataEngine
from engines.llm_engine import LlamaCppClient
from utils.json_utils import sanitize_for_json

LLAMA_SERVER_EXE = r"D:\Modelos-\llama-cpp-latest\llama-server.exe"
VENDAS_PATH = os.path.join(BACKEND_DIR, "uploads", "vendas_complexas_100k.csv")
LIQUOR_10K_PATH = os.path.join(BACKEND_DIR, "uploads", "Liquor_Sales_10k.csv")


def _get_gpu_vram_mib() -> int:
    try:
        out = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
            text=True,
            timeout=5,
        )
        return int(out.strip().splitlines()[0])
    except Exception:
        return -1


def _canonical_val(v: Any) -> Any:
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        if math.isnan(v) or math.isinf(v):
            return None
        return round(float(v), 4)
    if v is None:
        return None
    return str(v).strip().lower()


def _values_match(a: Any, b: Any, tol: float = 1e-2) -> bool:
    if a is None and b is None:
        return True
    if isinstance(a, bool) or isinstance(b, bool):
        return a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(float(a) - float(b)) <= tol * max(1.0, abs(float(b)))
    return _canonical_val(a) == _canonical_val(b)


def compare_result_to_oracle(actual_rows: List[Dict[str, Any]], oracle_rows: List[Dict[str, Any]], order_sensitive: bool = True) -> Tuple[bool, str]:
    """Compare Polars output rows to oracle rows ignoring arbitrary column alias names."""
    if actual_rows is None:
        return False, "actual_rows is None"
    if len(actual_rows) != len(oracle_rows):
        return False, f"row_count mismatch: got {len(actual_rows)}, expected {len(oracle_rows)}"
    if len(oracle_rows) == 0:
        return True, "both empty"

    def row_to_tuple(r: Dict[str, Any]) -> Tuple[Any, ...]:
        return tuple(_canonical_val(v) for v in r.values())

    act_list = list(actual_rows)
    ora_list = list(oracle_rows)
    if not order_sensitive:
        act_list = sorted(act_list, key=lambda r: tuple(str(_canonical_val(v)) for v in r.values()))
        ora_list = sorted(ora_list, key=lambda r: tuple(str(_canonical_val(v)) for v in r.values()))

    for idx, (ar, orow) in enumerate(zip(act_list, ora_list)):
        avals = list(ar.values())
        ovals = list(orow.values())
        if len(avals) != len(ovals):
            # Allow extra helper columns only if all oracle values are present in row
            matched = all(any(_values_match(av, ov) for av in avals) for ov in ovals)
            if not matched:
                return False, f"row {idx} col mismatch: got {avals}, expected {ovals}"
            continue
        if not all(_values_match(av, ov) for av, ov in zip(avals, ovals)):
            # Try sorted-within-row for multi-scalar single-row queries (e.g. min/max order)
            if len(ora_list) == 1 and all(any(_values_match(av, ov) for av in avals) for ov in ovals):
                continue
            return False, f"row {idx} value mismatch: got {avals}, expected {ovals}"
    return True, "exact match"


def build_benchmark_cases() -> List[Dict[str, Any]]:
    eng_l = DataEngine()
    assert eng_l.load_data(LIQUOR_10K_PATH)
    df_l = eng_l.df

    eng_v = DataEngine()
    assert eng_v.load_data(VENDAS_PATH)
    df_v = eng_v.df

    cases: List[Dict[str, Any]] = [
        # --- SUITE A: Liquor_Sales_10k.csv (15 questions) ---
        {
            "id": "A01", "suite": "Liquor_10k", "file": LIQUOR_10K_PATH, "order_sensitive": True,
            "question": "Quantos registros totais existem no arquivo de vendas de bebidas?",
            "oracle": df_l.select(pl.len().alias("count")).collect().to_dicts(),
        },
        {
            "id": "A02", "suite": "Liquor_10k", "file": LIQUOR_10K_PATH, "order_sensitive": True,
            "question": "Qual a data da venda mais antiga e da mais recente?",
            "oracle": df_l.select(pl.col("date").min().alias("min_date"), pl.col("date").max().alias("max_date")).collect().to_dicts(),
        },
        {
            "id": "A03", "suite": "Liquor_10k", "file": LIQUOR_10K_PATH, "order_sensitive": True,
            "question": "Qual é o valor total de vendas (sale_dollars) considerando todas as linhas?",
            "oracle": df_l.select(pl.col("sale_dollars").sum().alias("total_sales")).collect().to_dicts(),
        },
        {
            "id": "A04", "suite": "Liquor_10k", "file": LIQUOR_10K_PATH, "order_sensitive": True,
            "question": "Quantos condados (county) diferentes registraram vendas?",
            "oracle": df_l.select(pl.col("county").n_unique().alias("unique_counties")).collect().to_dicts(),
        },
        {
            "id": "A05", "suite": "Liquor_10k", "file": LIQUOR_10K_PATH, "order_sensitive": True,
            "question": "Quantos litros totais (volume_sold_liters) foram vendidos?",
            "oracle": df_l.select(pl.col("volume_sold_liters").sum().alias("total_liters")).collect().to_dicts(),
        },
        {
            "id": "A06", "suite": "Liquor_10k", "file": LIQUOR_10K_PATH, "order_sensitive": True,
            "question": "Qual o total de garrafas vendidas (bottles_sold) onde category_name contém 'Vodka'?",
            "oracle": df_l.filter(pl.col("category_name").cast(pl.String).str.to_lowercase().str.contains("vodka", literal=True)).select(pl.col("bottles_sold").sum().alias("total")).collect().to_dicts(),
        },
        {
            "id": "A07", "suite": "Liquor_10k", "file": LIQUOR_10K_PATH, "order_sensitive": True,
            "question": "Quantas vendas ocorreram na cidade de 'DES MOINES'?",
            "oracle": df_l.filter(pl.col("city").cast(pl.String).str.to_lowercase() == "des moines").select(pl.len().alias("count")).collect().to_dicts(),
        },
        {
            "id": "A08", "suite": "Liquor_10k", "file": LIQUOR_10K_PATH, "order_sensitive": True,
            "question": "Qual é a média de bottle_volume_ml?",
            "oracle": df_l.select(pl.col("bottle_volume_ml").mean().alias("avg_vol")).collect().to_dicts(),
        },
        {
            "id": "A09", "suite": "Liquor_10k", "file": LIQUOR_10K_PATH, "order_sensitive": True,
            "question": "Agrupe as vendas por city e liste as 10 cidades com maior soma de sale_dollars.",
            "oracle": df_l.group_by("city").agg(pl.col("sale_dollars").sum().alias("total")).sort("total", descending=True).limit(10).collect().to_dicts(),
        },
        {
            "id": "A10", "suite": "Liquor_10k", "file": LIQUOR_10K_PATH, "order_sensitive": True,
            "question": "Agrupe as vendas por category_name e mostre o Top 5 por soma de sale_dollars.",
            "oracle": df_l.group_by("category_name").agg(pl.col("sale_dollars").sum().alias("total")).sort("total", descending=True).limit(5).collect().to_dicts(),
        },
        {
            "id": "A11", "suite": "Liquor_10k", "file": LIQUOR_10K_PATH, "order_sensitive": True,
            "question": "Liste as 3 lojas (store_name) com o maior lucro absoluto estimado ((state_bottle_retail - state_bottle_cost) * bottles_sold).",
            "oracle": df_l.group_by("store_name").agg(((pl.col("state_bottle_retail") - pl.col("state_bottle_cost")) * pl.col("bottles_sold")).sum().alias("profit")).sort("profit", descending=True).limit(3).collect().to_dicts(),
        },
        {
            "id": "A12", "suite": "Liquor_10k", "file": LIQUOR_10K_PATH, "order_sensitive": False,
            "question": "Filtre vendas com date depois de 2015-01-01, agrupe por category_name e some bottles_sold (top 10 por soma decrescente).",
            "oracle": df_l.filter(pl.col("date") > pl.date(2015, 1, 1)).group_by("category_name").agg(pl.col("bottles_sold").sum().alias("total")).sort("total", descending=True).limit(10).collect().to_dicts(),
        },
        {
            "id": "A13", "suite": "Liquor_10k", "file": LIQUOR_10K_PATH, "order_sensitive": True,
            "question": "Qual vendor_name tem a maior quantidade de item_number únicos (top 1)?",
            "oracle": df_l.group_by("vendor_name").agg(pl.col("item_number").n_unique().alias("unique_items")).sort("unique_items", descending=True).limit(1).collect().to_dicts(),
        },
        {
            "id": "A14", "suite": "Liquor_10k", "file": LIQUOR_10K_PATH, "order_sensitive": True,
            "question": "Calcule a correlação de Pearson entre state_bottle_cost e bottles_sold.",
            "oracle": df_l.select(pl.corr("state_bottle_cost", "bottles_sold").alias("corr")).collect().to_dicts(),
        },
        {
            "id": "A15", "suite": "Liquor_10k", "file": LIQUOR_10K_PATH, "order_sensitive": True,
            "question": "Mostre a soma de sale_dollars agrupada por mes_ano em ordem cronológica crescente.",
            "oracle": df_l.group_by("mes_ano").agg(pl.col("sale_dollars").sum().alias("total")).sort("mes_ano", descending=False).collect().to_dicts(),
        },
        # --- SUITE B: vendas_complexas_100k.csv (10 questions) ---
        {
            "id": "B01", "suite": "Vendas_100k", "file": VENDAS_PATH, "order_sensitive": True,
            "question": "Qual a média de dias entre order_date e delivery_date (onde delivery_date não é nulo)?",
            "oracle": df_v.filter(pl.col("delivery_date").is_not_null()).select((pl.col("delivery_date") - pl.col("order_date")).dt.total_days().mean().alias("avg_days")).collect().to_dicts(),
        },
        {
            "id": "B02", "suite": "Vendas_100k", "file": VENDAS_PATH, "order_sensitive": False,
            "question": "Qual o lucro líquido total (valor_bruto - valor_desconto - valor_frete) agrupado por status_pedido?",
            "oracle": df_v.with_columns((pl.col("valor_bruto") - pl.col("valor_desconto") - pl.col("valor_frete")).alias("lucro")).group_by("status_pedido").agg(pl.col("lucro").sum().alias("total_lucro")).collect().to_dicts(),
        },
        {
            "id": "B03", "suite": "Vendas_100k", "file": VENDAS_PATH, "order_sensitive": False,
            "question": "Quantos pedidos existem agrupados por status_pedido?",
            "oracle": df_v.group_by("status_pedido").agg(pl.len().alias("count")).collect().to_dicts(),
        },
        {
            "id": "B04", "suite": "Vendas_100k", "file": VENDAS_PATH, "order_sensitive": False,
            "question": "Quantas entregas pendentes (delivery_date nulo) temos por status_pedido?",
            "oracle": df_v.filter(pl.col("delivery_date").is_null()).group_by("status_pedido").agg(pl.len().alias("pendentes")).collect().to_dicts(),
        },
        {
            "id": "B05", "suite": "Vendas_100k", "file": VENDAS_PATH, "order_sensitive": True,
            "question": "Qual a média de valor_frete para pedidos com status_pedido igual a 'Cancelled'?",
            "oracle": df_v.filter(pl.col("status_pedido") == "Cancelled").select(pl.col("valor_frete").mean().alias("avg_frete")).collect().to_dicts(),
        },
        {
            "id": "B06", "suite": "Vendas_100k", "file": VENDAS_PATH, "order_sensitive": True,
            "question": "Qual a diferença média em dias entre ship_date e delivery_date (onde ambos não são nulos)?",
            "oracle": df_v.filter(pl.col("delivery_date").is_not_null() & pl.col("ship_date").is_not_null()).select((pl.col("delivery_date") - pl.col("ship_date")).dt.total_days().mean().alias("avg_transit_days")).collect().to_dicts(),
        },
        {
            "id": "B07", "suite": "Vendas_100k", "file": VENDAS_PATH, "order_sensitive": True,
            "question": "Qual a média de valor_bruto dos pedidos com status_pedido igual a 'Processing'?",
            "oracle": df_v.filter(pl.col("status_pedido") == "Processing").select(pl.col("valor_bruto").mean().alias("avg_bruto")).collect().to_dicts(),
        },
        {
            "id": "B08", "suite": "Vendas_100k", "file": VENDAS_PATH, "order_sensitive": True,
            "question": "Qual a soma de valor_desconto para pedidos com status_pedido igual a 'Shipped'?",
            "oracle": df_v.filter(pl.col("status_pedido") == "Shipped").select(pl.col("valor_desconto").sum().alias("sum_desc")).collect().to_dicts(),
        },
        {
            "id": "B09", "suite": "Vendas_100k", "file": VENDAS_PATH, "order_sensitive": True,
            "question": "Quantos dias em média um pedido aguarda envio (ship_date - order_date) onde ship_date não é nulo?",
            "oracle": df_v.filter(pl.col("ship_date").is_not_null()).select((pl.col("ship_date") - pl.col("order_date")).dt.total_days().mean().alias("avg_wait")).collect().to_dicts(),
        },
        {
            "id": "B10", "suite": "Vendas_100k", "file": VENDAS_PATH, "order_sensitive": True,
            "question": "Qual o lucro líquido total (valor_bruto - valor_desconto - valor_frete) de todo o dataset?",
            "oracle": df_v.select((pl.col("valor_bruto") - pl.col("valor_desconto") - pl.col("valor_frete")).sum().alias("total_lucro")).collect().to_dicts(),
        },
    ]

    for c in cases:
        c["oracle"] = sanitize_for_json(c["oracle"])
    return cases


DEFAULT_MODELS = [
    {
        "name": "LFM3-1.7B-Q4_K_M",
        "path": r"D:\Modelos-\gguf\LFM3-1.7B-Q4_K_M.gguf",
        "args": ["-ngl", "99", "-fa", "on", "-ctk", "q8_0", "-ctv", "q8_0", "-c", "8192", "--jinja"],
        "enable_thinking": False,
        "use_gbnf": True,
    },
    {
        "name": "Mellum2.1-12B-A2.5B-Thinking-MXFP4",
        "path": r"D:\Modelos-\gguf\Mellum2.1-12B-A2.5B-Thinking-MXFP4_MOE.gguf",
        "args": ["-ngl", "99", "--n-cpu-moe", "12", "-fa", "on", "-ctk", "q8_0", "-ctv", "q8_0", "-c", "8192", "--jinja", "--reasoning-format", "deepseek"],
        "enable_thinking": True,
        "use_gbnf": False,
    },
    {
        "name": "MiniCPM5-15B-A2.5B-IQ4_XS",
        "path": r"D:\Modelos-\gguf\MiniCPM5-15B-A2.5B-IQ4_XS.gguf",
        "args": ["-ngl", "99", "--n-cpu-moe", "16", "-fa", "on", "-ctk", "q8_0", "-ctv", "q8_0", "-c", "8192", "--jinja", "--reasoning-format", "deepseek"],
        "enable_thinking": True,
        "use_gbnf": False,
    },
    {
        "name": "Inkling-2-Mini-UD-IQ4_XS",
        "path": r"D:\Modelos-\gguf\Inkling-2-Mini-UD-IQ4_XS.gguf",
        "args": ["-ngl", "99", "--n-cpu-moe", "24", "-fa", "on", "-ctk", "q8_0", "-ctv", "q8_0", "-c", "8192", "--jinja", "--reasoning-format", "deepseek"],
        "enable_thinking": True,
        "use_gbnf": False,
    },
]


def _kill_existing_llama_servers():
    subprocess.run(["taskkill", "/F", "/IM", "llama-server.exe"], capture_output=True)
    time.sleep(1.0)


def _launch_and_wait(cmd: List[str], port: int, log_path: str, spec_name: str) -> subprocess.Popen:
    log_f = open(log_path, "w", encoding="utf-8", errors="replace")
    proc = subprocess.Popen(cmd, stdout=log_f, stderr=subprocess.STDOUT)

    deadline = time.time() + 120.0
    url = f"http://127.0.0.1:{port}/health"
    while time.time() < deadline:
        if proc.poll() is not None:
            log_f.close()
            raise RuntimeError(f"llama-server exited early ({proc.returncode}) for {spec_name}. See {log_path}")
        try:
            r = httpx.get(url, timeout=2.0)
            if r.status_code == 200:
                return proc
        except Exception:
            pass
        time.sleep(1.5)
    proc.terminate()
    log_f.close()
    raise TimeoutError(f"Timed out waiting for llama-server ({spec_name}). See {log_path}")


def _strip_cpu_moe_args(args: List[str]) -> List[str]:
    out: List[str] = []
    skip_next = False
    for a in args:
        if skip_next:
            skip_next = False
            continue
        if a == "--n-cpu-moe":
            skip_next = True
            continue
        out.append(a)
    return out


def _start_server(spec: Dict[str, Any], port: int = 8089) -> Tuple[subprocess.Popen, str]:
    log_path = os.path.join(BACKEND_DIR, f"llama_bench_{spec['name']}.log")
    cmd = [LLAMA_SERVER_EXE, "-m", spec["path"], "--host", "127.0.0.1", "--port", str(port), "--cache-reuse", "256"] + spec["args"]
    try:
        proc = _launch_and_wait(cmd, port, log_path, spec["name"])
        return proc, log_path
    except RuntimeError as first_err:
        # Automatic VRAM OOM fallback: force all MoE FFN experts onto 64GB host RAM
        if "--n-cpu-moe" not in spec["args"]:
            raise first_err
        _kill_existing_llama_servers()
        fallback_log = os.path.join(BACKEND_DIR, f"llama_bench_{spec['name']}_fallback.log")
        fallback_args = _strip_cpu_moe_args(spec["args"]) + ["-ot", ".ffn_.*_exps.=CPU"]
        fallback_cmd = [LLAMA_SERVER_EXE, "-m", spec["path"], "--host", "127.0.0.1", "--port", str(port), "--cache-reuse", "256"] + fallback_args
        print(f"[{spec['name']}] Primary launch failed ({first_err}); retrying with full MoE CPU offload (-ot .ffn_.*_exps.=CPU)...")
        proc = _launch_and_wait(fallback_cmd, port, fallback_log, spec["name"])
        return proc, fallback_log


async def evaluate_model(spec: Dict[str, Any], cases: List[Dict[str, Any]], port: int = 8089) -> Dict[str, Any]:
    if not os.path.exists(spec["path"]):
        return {"model": spec["name"], "status": "missing_file", "path": spec["path"]}

    _kill_existing_llama_servers()
    vram_before = _get_gpu_vram_mib()
    proc = None
    try:
        proc, log_path = _start_server(spec, port=port)
        vram_loaded = _get_gpu_vram_mib()
        client = LlamaCppClient(base_url=f"http://127.0.0.1:{port}", model=spec["name"], timeout_s=120.0)
        de = DataEngine()
        agent = AnalystAgent(de, llm_client=client)

        results = []
        peak_vram = vram_loaded
        passed_a = 0
        passed_b = 0
        attempt1_ok = 0
        latencies = []
        tps_values = []

        for c in cases:
            res = await agent.plan_and_execute(
                c["question"],
                c["file"],
                use_gbnf=spec["use_gbnf"],
                enable_thinking=spec["enable_thinking"],
            )
            cur_vram = _get_gpu_vram_mib()
            if cur_vram > peak_vram:
                peak_vram = cur_vram

            elapsed = float(res.get("elapsed_s") or 0.0)
            latencies.append(elapsed)
            if res.get("decode_tps"):
                tps_values.append(float(res["decode_tps"]))
            if res.get("attempt1_valid"):
                attempt1_ok += 1

            if res.get("error"):
                ok, reason = False, res["error"]
            else:
                ok, reason = compare_result_to_oracle(res["data"], c["oracle"], order_sensitive=c["order_sensitive"])

            if ok:
                if c["suite"] == "Liquor_10k":
                    passed_a += 1
                else:
                    passed_b += 1

            print(f"[{spec['name']}] {c['id']} {'PASS' if ok else 'FAIL'} ({elapsed:.2f}s) - {reason[:90]}")
            results.append({
                "id": c["id"],
                "suite": c["suite"],
                "ok": ok,
                "reason": reason,
                "elapsed_s": round(elapsed, 3),
                "decode_tps": res.get("decode_tps"),
                "attempt1_valid": bool(res.get("attempt1_valid")),
                "actual": sanitize_for_json(res.get("data", []))[:5] if not ok else None,
                "oracle": c["oracle"][:5] if not ok else None,
            })

        # 5-question determinism check
        det_matches = 0
        for idx in range(min(5, len(cases))):
            c = cases[idx]
            r2 = await agent.plan_and_execute(
                c["question"],
                c["file"],
                use_gbnf=spec["use_gbnf"],
                enable_thinking=spec["enable_thinking"],
            )
            first_ok = results[idx]["ok"]
            r2_ok = False if r2.get("error") else compare_result_to_oracle(r2["data"], c["oracle"], c["order_sensitive"])[0]
            if r2_ok == first_ok and (r2.get("data") == results[idx].get("actual") or (first_ok and r2_ok)):
                det_matches += 1

        lat_sorted = sorted(latencies)
        p95_idx = min(len(lat_sorted) - 1, int(0.95 * len(lat_sorted)))
        return {
            "model": spec["name"],
            "status": "completed",
            "total_cases": len(cases),
            "passed_total": passed_a + passed_b,
            "accuracy_pct": round((passed_a + passed_b) / len(cases) * 100.0, 1),
            "suite_a_passed": passed_a,
            "suite_b_passed": passed_b,
            "attempt1_valid_pct": round(attempt1_ok / len(cases) * 100.0, 1),
            "determinism_5": f"{det_matches}/5",
            "mean_latency_s": round(sum(latencies) / len(latencies), 2) if latencies else 0.0,
            "p95_latency_s": round(lat_sorted[p95_idx], 2) if lat_sorted else 0.0,
            "avg_decode_tps": round(sum(tps_values) / len(tps_values), 2) if tps_values else None,
            "vram_before_mib": vram_before,
            "vram_loaded_mib": vram_loaded,
            "peak_vram_mib": peak_vram,
            "log_path": log_path,
            "cases": results,
        }
    except Exception as exc:
        return {"model": spec["name"], "status": "failed", "error": str(exc)}
    finally:
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        _kill_existing_llama_servers()


async def main_async(selected: Optional[List[str]]):
    cases = build_benchmark_cases()
    specs = [m for m in DEFAULT_MODELS if not selected or m["name"] in selected]

    out_json = os.path.join(BACKEND_DIR, "benchmark_ir_comparison.json")
    existing_by_model: Dict[str, Dict[str, Any]] = {}
    if os.path.exists(out_json):
        try:
            with open(out_json, "r", encoding="utf-8") as f:
                prior = json.load(f)
            for item in prior.get("models", []):
                if item.get("model"):
                    existing_by_model[item["model"]] = item
        except Exception:
            pass

    for spec in specs:
        print(f"\n=== Benchmarking {spec['name']} ===")
        summary = await evaluate_model(spec, cases)
        existing_by_model[spec["name"]] = summary

    # Preserve canonical model order from DEFAULT_MODELS + any extras
    ordered_names = [m["name"] for m in DEFAULT_MODELS if m["name"] in existing_by_model]
    for name in existing_by_model:
        if name not in ordered_names:
            ordered_names.append(name)
    summaries = [existing_by_model[n] for n in ordered_names]

    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(sanitize_for_json({"timestamp": datetime.now().isoformat(), "models": summaries}), f, indent=2, ensure_ascii=False)

    md_lines = [
        "# Benchmark IR Determinístico (The Council v2 — Polars QueryPlan + llama-server.exe b12977)",
        "",
        "| Modelo | Status | Score Global | Suite A (Liquor 10k) | Suite B (Vendas 100k) | Schema 1ª Tent. | Determinismo | Latência Média / P95 | Decode tok/s | Pico VRAM |",
        "| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
    ]
    for s in summaries:
        if s["status"] != "completed":
            md_lines.append(f"| {s['model']} | {s['status']} | - | - | - | - | - | - | - | {s.get('error', '')} |")
        else:
            md_lines.append(
                f"| {s['model']} | ok | **{s['passed_total']}/{s['total_cases']} ({s['accuracy_pct']}%)** | "
                f"{s['suite_a_passed']}/15 | {s['suite_b_passed']}/10 | {s['attempt1_valid_pct']}% | "
                f"{s['determinism_5']} | {s['mean_latency_s']}s / {s['p95_latency_s']}s | "
                f"{s['avg_decode_tps'] or '-'} | {s['peak_vram_mib']} MiB |"
            )

    out_md = os.path.join(BACKEND_DIR, "benchmark_ir_comparison.md")
    with open(out_md, "w", encoding="utf-8") as f:
        f.write("\n".join(md_lines) + "\n")
    print(f"\nSaved {out_json} and {out_md}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--models", nargs="*", default=None)
    args = parser.parse_args()
    asyncio.run(main_async(args.models))
