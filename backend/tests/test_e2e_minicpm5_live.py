import os
import httpx
import pytest
from fastapi.testclient import TestClient


def _llama_server_online() -> bool:
    url = os.getenv("LLAMA_BASE_URL", "http://127.0.0.1:8089").rstrip("/") + "/health"
    try:
        return httpx.get(url, timeout=1.5).status_code == 200
    except Exception:
        return False


pytestmark = pytest.mark.skipif(
    not _llama_server_online(),
    reason="Live llama-server.exe on 127.0.0.1:8089 is offline; skipping live E2E tests.",
)


def test_live_e2e_minicpm5_fastapi_flows(monkeypatch):
    monkeypatch.setenv("SKIP_WARMUP", "1")
    from main import app

    liquor_10k = os.path.join(os.path.dirname(__file__), "../uploads/Liquor_Sales_10k.csv")
    vendas_100k = os.path.join(os.path.dirname(__file__), "../uploads/vendas_complexas_100k.csv")

    with TestClient(app) as client:
        # Flow 1: A14 Pearson correlation on Liquor_Sales_10k.csv
        r1 = client.post(
            "/chat",
            json={
                "message": "Calcule a correlação de Pearson entre state_bottle_cost e bottles_sold.",
                "session_id": "live_e2e_1",
                "file_path": liquor_10k,
            },
        )
        assert r1.status_code == 200
        d1 = r1.json()
        assert d1["status"] == "success"
        assert d1["agent"] == "analyst"
        assert "{" not in d1["response"] and "```" not in d1["response"]
        assert d1["visual_data"] and len(d1["visual_data"]) == 1
        corr_val = list(d1["visual_data"][0].values())[0]
        assert abs(float(corr_val) - (-0.006898)) < 1e-3

        # Flow 2: B02 Derived net profit on vendas_complexas_100k.csv
        r2 = client.post(
            "/chat",
            json={
                "message": "Qual o lucro líquido total (valor_bruto - valor_desconto - valor_frete) agrupado por status_pedido?",
                "session_id": "live_e2e_2",
                "file_path": vendas_100k,
            },
        )
        assert r2.status_code == 200
        d2 = r2.json()
        assert d2["status"] == "success"
        assert d2["agent"] == "analyst"
        assert d2["visual_data"] and len(d2["visual_data"]) == 4
        statuses = {row["status_pedido"] for row in d2["visual_data"]}
        assert statuses == {"Processing", "Cancelled", "Delivered", "Shipped"}

        # Flow 3: Bar chart request on vendas_complexas_100k.csv
        r3 = client.post(
            "/chat",
            json={
                "message": "Gere um gráfico de barras do lucro líquido (valor_bruto - valor_desconto - valor_frete) por status_pedido.",
                "session_id": "live_e2e_3",
                "file_path": vendas_100k,
            },
        )
        assert r3.status_code == 200
        d3 = r3.json()
        assert d3["status"] == "success"
        assert d3["visual_config"] is not None
        assert d3["visual_config"]["chart_type"] == "bar"
        assert d3["visual_data"] and len(d3["visual_data"]) == 4
        cols = set(d3["visual_data"][0].keys())
        assert d3["visual_config"]["x_axis"] in cols
        assert d3["visual_config"]["y_axis"] in cols

        # Flow 4: Executive report routed cleanly to reporting agent using ArtifactStore
        r4 = client.post(
            "/chat",
            json={
                "message": "Gere um relatório executivo do que descobrimos.",
                "session_id": "live_e2e_4",
                "file_path": vendas_100k,
            },
        )
        assert r4.status_code == 200
        d4 = r4.json()
        assert d4["status"] == "success"
        assert d4["agent"] == "reporting"
        assert "Nenhuma análise foi realizada ainda" not in d4["response"]
        assert len(d4["response"].strip()) > 40
