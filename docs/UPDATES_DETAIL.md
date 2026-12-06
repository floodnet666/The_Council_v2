# Detalhamento das Atualizações Arquiteturais — The Council 2.0

Consolidação técnica das evoluções implementadas desde a migração para a arquitetura determinística baseada em IR Polars.

---

## 1. Overhaul IR Polars Tipado, GBNF & `llama-server.exe` (2026-12-04)

- **Substituição de `ChatOllama` por `LlamaCppClient`** (`backend/engines/llm_engine.py`): cliente assíncrono via `httpx` para `llama-server.exe` (`llama.cpp b12977`, porta `8089`), adotando `MiniCPM5-15B-A2.5B-IQ4_XS` com `response_format` (`json_schema`), suporte opcional a gramática GBNF (`grammar_builder.py`), `temperature=0.0` e limpeza de blocos `<think>...</think>`.
- **IR Relacional (`schemas/query_plan.py` + `engines/polars_compiler.py`)**: substituição de SQL livre por `QueryPlan` validado em Stage A e compilado diretamente em `pl.LazyFrame`, com diagnóstico Stage B de relaxamento de predicados em consultas vazias.
- **Segurança & Higiene no `DataEngine` e `SemanticEngine`**:
  - Remoção definitiva do método `execute_python()` (risco de RCE) e de stubs legados.
  - Migração de `.collect(streaming=True)` para `.collect(engine="streaming")`.
  - Correção de limpeza monetária com `literal=True`, fronteiras de palavra (`(?:^|_)...(?:_|$)`) nos padrões semânticos e proteção de anos inteiros (`1900..2100`) contra conversão indevida para `pl.Date`.
  - Sanitização rigorosa de JSON (`backend/utils/json_utils.py`: `NaN`/`Inf` → `None`, `allow_nan=False`).
- **Benchmark IR (25 questões)**: `MiniCPM5-15B-A2.5B-IQ4_XS` alcançou **24/25 (96,0%)**, **100%** schema válido na 1ª tentativa e **5/5** determinismo (`backend/benchmark_ir_comparison.md`).

---

## 2. Datas Relativas, Bounds Globais > 500 MB & Multilíngue Estrito (2026-12-04)

- **Operadores Temporais Relativos**: adição de `last_n_months` e `last_n_days` em `FilterSpec`, `grammar_builder.py` e `polars_compiler.py`, com pré-cálculo via streaming `pl.col(c).max().dt.offset_by(...)`.
- **Bounds Globais Streaming (`data_engine.py`)**: arquivos `> 500 MB` (ex.: `Liquor_Sales.csv`, 4,77 GB / 19,6M linhas) executam passada streaming global para apurar contagem real de linhas e intervalo completo `[min_date..max_date]` sem truncar na amostra de 10k.
- **Guarda Stage B Anti-Dump (`analyst_agent.py`)**: detecta consultas analíticas/Top-N sem agregação ou limite e aciona 1 reparo dirigido.
- **Módulo Multilíngue (`backend/utils/language_utils.py`)**: detecção por turno (`pt`, `it`, `en`, `es`, `fr`, `de`) removendo identificadores `snake_case` antes da classificação, com prompts e mensagens localizados propagados por todo o grafo.

---

## 3. `DecisionEngine` (`THX-01` CPU), `CompositeQueryPlan` & Decomposição Dependente (2026-12-04)

- **`DecisionEngine` (`backend/engines/decision_engine.py`)**: carrega `doofz/THX-01` em CPU (`0 MB` VRAM) no `lifespan` do FastAPI para `route_intent`, `classify_query` e verificação de alinhamento; implementa poda léxica multilíngue `< 2 ms` com tags de desambiguação e tolerância a typos (`difflib` + NFKD).
- **`CompositeQueryPlan` & `StepFilterSpec`**: suporta 1 a 4 passos nomeados (`NamedQueryStep`), filtros dependentes entre passos (`step_filters`) e comparação determinística de rankings (`RankComparisonSpec` + `overlap_details`).
- **Consolidação Canônica no Servidor**: `normalize_case=True` fixado no servidor (removido do JSON Schema mutável pelo LLM) e `_canonical_text_expr` normalizando espaços, caixa e diacríticos latinos em `group_by` e filtros (`eq`/`contains_ci`).
- **Higiene de Dados Sujos & Abstenção**: sentinelas `_DIRTY_NULL_VALUES`, tolerância numérica `>= 80%`, parsing combinado de datas via `pl.coalesce()`, abstenção estruturada via `unanswerable_reason` e supressão de `top1_share_pct`/`top3_share_pct` em `stats_dossier.py` quando `truncated_by_limit=True`.
- **Benchmark Permanente 8 Eixos (`k=3`)**: **8/8 PASS**, `Pass^3 = True` em PT/IT/EN/Typos, Grounding **15/15**, `0` timeouts (`backend/benchmark_reliability_report.md`).

---

## 4. Expansão de Gráficos (4 → 12 Tipos Plotly) & Auditoria Visual (2026-12-04 / 2026-12-05)

- **Contrato Unificado (`query_plan.py`, `operations.py`, `grammar_builder.py`, `chart_mapper.py`, `ChartRenderer.tsx`)**:
  - 12 tipos suportados: `bar`, `horizontal_bar`, `grouped_bar`, `stacked_bar`, `line`, `area`, `pie`, `donut`, `scatter`, `histogram`, `box` e `heatmap`.
  - Novos campos em `ChartSchema`: `color_by`, `z_axis`, `orientation`, `barmode`, `x_scale`, `y_scale`.
  - Ordenação cronológica ascendente garantida no servidor via `sort_dataframe_for_chart()` para `line`/`area`.
  - Guarda Stage B impedindo agregação indevida em gráficos de distribuição (`box`/`histogram`).
- **Bateria Verificada de 10 Tipos (`run_chart_10_types_benchmark.py`)**: **10/10 (100,0%) PASS** com `p50 = 11,83s`, `max = 18,33s` e renderização automática de 10 PNGs de auditoria via Plotly + Kaleido (`backend/benchmark_charts_10_report.md`).

---

## 5. Frontend *Enterprise Minimalist Dark* (WCAG AA), Lint Zero & Launchers

- **Acessibilidade e Responsividade (`frontend/`)**: token `--color-neon-blue`, contraste WCAG AA ≥ 4.5:1 (`placeholder-zinc-400`, `text-zinc-400`), `aria-label` e alvos de toque `>= 44×44px` em `ChatInterface.tsx`, drawer de navegação móvel em `app/page.tsx` e tipagem estrita TypeScript (`0` erros em `tsc --noEmit` e `npm run build`).
- **Qualidade Contínua**: `ruff check --select F,E9,B` com `0` erros e suíte offline `pytest` com **73 passed**.
- **Launchers 1-Clique (`scripts/`)**: `launch_the_council.bat`, `stop_the_council.bat` e `start_llama_council.ps1`.
