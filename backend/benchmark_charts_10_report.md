# 10-Chart-Type Verification Benchmark Report (20261205_075904)

- **Score**: **10/10 (100.0%)**
- **SLA**: `p50=11.83s`, `p95=18.33s`, `max=18.33s`

| # | Tipo Esperado | Tipo Gerado | Eixos & Escalas | Linhas | Latência | Status |
| :--- | :--- | :--- | :--- | ---: | ---: | :--- |
| `01_bar` | `bar` | `bar` | x=`region` (category), y=`total_revenue` (linear), orient=`v` | 4 | 8.97s | PASS |
| `02_horizontal_bar` | `horizontal_bar` | `horizontal_bar` | x=`category` (linear), y=`total_revenue` (category), orient=`h` | 5 | 9.02s | PASS |
| `03_grouped_bar` | `grouped_bar` | `grouped_bar` | x=`region` (category), y=`total_revenue` (linear), color=`channel`, barmode=`group`, orient=`v` | 12 | 15.96s | PASS |
| `04_stacked_bar` | `stacked_bar` | `stacked_bar` | x=`region` (category), y=`total_revenue` (linear), color=`channel`, barmode=`stack`, orient=`v` | 12 | 12.68s | PASS |
| `05_line` | `line` | `line` | x=`mes_ano` (date), y=`total_revenue` (linear) | 6 | 11.83s | PASS |
| `06_area` | `area` | `area` | x=`mes_ano` (date), y=`total_profit` (linear) | 6 | 18.33s | PASS |
| `07_pie` | `pie` | `pie` | x=`channel` (category), y=`total_revenue` (linear) | 3 | 9.43s | PASS |
| `08_scatter` | `scatter` | `scatter` | x=`unit_price` (linear), y=`units_sold` (linear) | 120 | 11.89s | PASS |
| `09_histogram` | `histogram` | `histogram` | x=`revenue` (linear), y=`None` (linear) | 120 | 8.91s | PASS |
| `10_box` | `box` | `box` | x=`region` (category), y=`units_sold` (linear) | 120 | 8.87s | PASS |