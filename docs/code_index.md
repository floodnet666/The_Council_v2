# The Council 2.0 — Índice de Código

Mapa atualizado dos módulos ativos do repositório.

## Raiz
- `README.md` — visão geral, benchmarks verificados e guia de inicialização rápida.
- `ARCHITECTURE.md` — arquitetura técnica completa (agentes, IR Polars, THX-01, grafo e API).
- `PRODUCT.md` — posicionamento de produto, personas e diretrizes de design (*Enterprise Minimalist Dark* / WCAG AA).
- `CHANGELOG.md` — histórico cirúrgico de alterações e evidências verificadas.
- `prd_content.md` — documento original de requisitos de produto.

## `backend/`
Núcleo Python (gerenciado via `uv`, Python `>= 3.11`).

- `main.py` — API FastAPI (`/`, `/health`, `/chat`, `/upload`), `lifespan` (warmup `THX-01`, `MemoryEngine`, `AsyncSqliteSaver`), proteção contra path traversal e timeout global (`REQUEST_TIMEOUT_S`).
- `pyproject.toml` / `uv.lock` — dependências e grupos de desenvolvimento (`pytest`, `hypothesis`, `pytest-xdist`).
- `.env.example` — variáveis de configuração do `llama-server.exe`, portas e timeouts.

### `backend/agents/`
- `router_agent.py` — classificação de intenção (`reporting > librarian > general > designer > analyst`) e sinalização de gráficos.
- `analyst_agent.py` — geração de `QueryPlan` / `CompositeQueryPlan`, guarda Stage B, abstenção e verbalização localizada.
- `designer_agent.py` — geração determinística e fallback estruturado de `ChartSchema` (12 tipos Plotly).
- `librarian_agent.py` — consulta RAG sobre documentação técnica via FAISS.
- `reporting_agent.py` — geração de relatórios executivos ancorados no `ArtifactStore`.
- `general_agent.py` — atendimento conversacional multilíngue.

### `backend/engines/`
- `llm_engine.py` — `LlamaCppClient` assíncrono (`httpx`) para `llama-server.exe` com JSON Schema, GBNF, thinking e diagnóstico de erros.
- `decision_engine.py` — `DecisionEngine` com `doofz/THX-01` em CPU e poda léxica multilíngue `<2ms` tolerante a typos.
- `data_engine.py` — ingestão universal CSV/Parquet, normalização de cabeçalhos, higiene de dados sujos, cache thread-safe e bounds globais streaming (`> 500 MB`).
- `semantic_engine.py` — inferência semântica de tipos (numérico/data `>= 80%`, moeda, booleano, ID, categoria).
- `grammar_builder.py` — gerador dinâmico de JSON Schema (`build_dataset_json_schema`, `build_composite_json_schema`) e gramática GBNF (`build_dataset_gbnf`).
- `polars_compiler.py` — validador Stage A, compilador puro `pl.LazyFrame`, executor composto (`StepFilterSpec`), normalização canônica e diagnóstico Stage B.
- `stats_dossier.py` — dossiê estatístico determinístico (univariado, concentração com `scope_note`, OLS/$R^2$, Pearson + `spurious_risk`).
- `chart_mapper.py` — mapeador Grammar-of-Graphics determinístico para os 12 tipos Plotly e ordenação temporal (`sort_dataframe_for_chart`).
- `artifact_store.py` — persistência atômica de artefatos por sessão para relatórios.
- `memory_engine.py` — índice vetorial FAISS (`all-MiniLM-L6-v2`).
- `query_engine.py` / `visualization_engine.py` — módulos legados mantidos por compatibilidade com testes históricos.

### `backend/schemas/`
- `query_plan.py` — contratos Pydantic `QueryPlan`, `CompositeQueryPlan`, `NamedQueryStep`, `FilterSpec`, `StepFilterSpec`, `RankComparisonSpec`, `SUPPORTED_CHART_TYPES`.
- `operations.py` — `ChartSchema` (12 tipos + `color_by`, `z_axis`, `orientation`, `barmode`, `x_scale`, `y_scale`) e `PolarsOperation`.

### `backend/utils/`
- `language_utils.py` — detecção de idioma (`pt`, `it`, `en`, `es`, `fr`, `de`) imune a colunas `snake_case` e templates localizados.
- `json_utils.py` — `sanitize_for_json()` e `safe_json_dumps()` (`allow_nan=False`).
- `chart_validators.py` — validadores determinísticos de tipo, eixos, dtypes, escalas, monotonicidade e oráculos Polars.
- `benchmark_evaluators.py` — avaliadores determinísticos (`verify_grounded_response`, `compute_pass_k`, checagem de falácias).
- `logging_config.py` — configuração estruturada do `loguru`.

### `backend/workflow/`
- `graph.py` — definição do grafo LangGraph (nós, arestas condicionais e `reflection_node`).
- `state.py` — definição de `AgentState` e `manage_messages`.

### `backend/scripts/`
- `run_ir_model_benchmark.py` — benchmark comparativo de 25 questões IR contra oráculos Polars.
- `run_reliability_benchmark.py` — benchmark permanente ao vivo de 8 eixos (`Pass^3`, typos, multi-turn, dirty data, grounding, abstention, SLA).
- `run_chart_10_types_benchmark.py` — bateria ao vivo de 10 tipos de gráfico com renderização PNG via Plotly/Kaleido.

### `backend/tests/`
- `test_p0_p1_fixes.py`, `test_polars_ir_engine.py`, `test_llama_engine_and_workflow.py` — suíte TDD do IR Polars, compilador, `LlamaCppClient` e correções P0/P1.
- `test_relative_dates_and_language.py` — datas relativas (`last_n_months`/`last_n_days`), bounds globais e detecção multilíngue.
- `test_composite_and_decision_engine.py` — `CompositeQueryPlan`, consolidação case-insensitive, `DecisionEngine` e `stats_dossier`.
- `test_dirty_data_and_reliability_suite.py` — higiene de dados sujos (`datasets/dirty_sales_trap.csv`), `StepFilterSpec`, abstenção e avaliadores.
- `test_chart_10_types_suite.py` — validação dos 12 tipos de gráfico (`datasets/chart_benchmark_dataset.csv`).
- `test_universal_ingestion.py`, `test_data_engine_property.py` — ingestão universal e testes baseados em propriedades (`hypothesis`).
- `test_e2e_minicpm5_live.py` — testes E2E ao vivo contra `MiniCPM5-15B-A2.5B-IQ4_XS`.

## `frontend/`
Aplicação web Next.js 16 + React 19 + Tailwind CSS 4 + Plotly.js 3.3.

- `app/page.tsx` — layout principal responsivo com drawer móvel e gestão de sessões.
- `app/globals.css` — tokens de tema *Enterprise Minimalist Dark* (WCAG AA).
- `components/ChatInterface.tsx` — interface conversacional com upload de CSV/Parquet, acessibilidade ARIA e alvos de toque `>= 44px`.
- `components/ChartRenderer.tsx` — renderizador Plotly (`buildPlotlySpec`) cobrindo todos os 12 tipos de gráfico.
- `components/DataTable.tsx` — tabela paginada/virtualizada com tratamento de agregações unitárias.
- `tests-e2e/a11y-theme.spec.ts`, `tests-e2e/analysis-flow.spec.ts` — testes E2E e acessibilidade em Playwright.

## `scripts/`
- `launch_the_council.bat` — inicializa `llama-server.exe`, backend FastAPI e frontend Next.js com 1 clique.
- `stop_the_council.bat` — encerra com segurança apenas os processos nas portas `8089`, `8000` e `3000`.
- `start_llama_council.ps1` — inicialização configurada do `llama-server.exe` (`MiniCPM5-15B-A2.5B-IQ4_XS`).

## `docs/`
- `code_index.md` — este índice.
- `polars_optimization.md` — práticas de streaming, cache e timeouts para datasets massivos (`> 500 MB`).
- `UPDATES_DETAIL.md` — histórico consolidado das evoluções arquiteturais.
