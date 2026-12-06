# 8-Axis Precision & Reliability Benchmark Report (20261204_193203)

- **Runs `k`**: `3` | **Total Live Turns**: `19`
- **Axis 1 & 7 (`Pass^3` + Typos + Cross-Lingual)**: `unique_data_hashes=1`
  - `pt`: `Pass@1=True`, `Pass^3=True` (`3/3`)
  - `it`: `Pass@1=True`, `Pass^3=True` (`3/3`)
  - `en`: `Pass@1=True`, `Pass^3=True` (`3/3`)
  - `pt_typo`: `Pass@1=True`, `Pass^3=True` (`3/3`)
- **Axis 2 (Compound + Dependent `step_filters`)**: `compound=True`, `dependent_step_filters=True`
- **Axis 3 (Multi-Turn Scope Inheritance & Reset)**: `T1=True`, `T2_inherit=True`, `T3_reset=True`
- **Axis 4 (Dirty-Data Hygiene)**: `pass=True`, `observed=[2100.5, 2450.0]`
- **Axis 5 (Automated Grounding)**: `15/15` clean
- **Axis 6 (Adversarial Abstention)**: `pass=True` (`Não é possível responder com os dados disponíveis: O dataset não contém coluna de imposto ICMS nem coluna de cliente. Não é possível derivar ICMS nem agrupar por cliente a partir das colunas disponíveis (date, city, product, quantity, revenue, ano, mes_ano, dia_semana_idx).`)
- **Axis 8 (SLA)**: `p50=16.4s`, `p95=83.28s`, `max=83.28s`, `timeouts=0`
