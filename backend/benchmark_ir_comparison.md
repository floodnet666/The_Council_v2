# Benchmark IR Determinístico (The Council v2 — Polars QueryPlan + llama-server.exe b12977)

| Modelo | Status | Score Global | Suite A (Liquor 10k) | Suite B (Vendas 100k) | Schema 1ª Tent. | Determinismo | Latência Média / P95 | Decode tok/s | Pico VRAM |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| LFM3-1.7B-Q4_K_M | ok | **7/25 (28.0%)** | 5/15 | 2/10 | 100.0% | 1/5 | 1.21s / 2.35s | 148.54 | 1903 MiB |
| Mellum2.1-12B-A2.5B-Thinking-MXFP4 | ok | **21/25 (84.0%)** | 11/15 | 10/10 | 96.0% | 4/5 | 35.72s / 77.55s | 36.63 | 5070 MiB |
| MiniCPM5-15B-A2.5B-IQ4_XS | ok | **24/25 (96.0%)** | 14/15 | 10/10 | 100.0% | 5/5 | 19.56s / 45.58s | 31.2 | 4992 MiB |
