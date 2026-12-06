# The Council 2.0 — Status de Implementação

Estado consolidado da plataforma em **2026-12-06**.

---

## Componentes Implementados

### 1. Agentes e Grafo (`backend/agents/`, `backend/workflow/`)
- `RouterAgent` — roteamento multilíngue com fronteiras de palavra (`\b`), prioridade `reporting > librarian > general > designer > analyst` e integração com `DecisionEngine`.
- `AnalystAgent` — pipeline completo com poda `<2ms`, geração de `QueryPlan` / `CompositeQueryPlan`, validação Stage A, compilação Polars, guarda Stage B (Top-N e distribuição `box`/`histogram`), `StatsDossier`, abstenção (`unanswerable_reason`), verbalização multilíngue e persistência em `ArtifactStore`.
- `reflection_node` — guarda anti-vazamento de JSON limitada a `reflection_retries <= 1`.
- `DesignerAgent` — geração determinística + fallback estruturado de `ChartSchema` para **12 tipos Plotly**.
- `LibrarianAgent` — RAG com FAISS (`MemoryEngine`).
- `ReportingAgent` — síntese executiva ancorada em artefatos reais da sessão (`ArtifactStore`).
- `GeneralAgent` — conversação multilíngue.
- Persistência de estado por sessão com `AsyncSqliteSaver` (`the_council.db`) e `last_turn_summary`.

### 2. Motores Core (`backend/engines/`)
- `LlamaCppClient` (`llm_engine.py`) — cliente assíncrono `httpx` para `llama-server.exe` (`MiniCPM5-15B-A2.5B-IQ4_XS`), JSON Schema/GBNF, thinking e classificação `TIMEOUT:`/`CONNECTION_ERROR:`.
- `DecisionEngine` (`decision_engine.py`) — `doofz/THX-01` em CPU (`0 MB` VRAM) + poda léxica multilíngue `<2ms` com `difflib`.
- `DataEngine` (`data_engine.py`) + `SemanticEngine` (`semantic_engine.py`) — ingestão universal CSV/Parquet, higiene de dados sujos, cache thread-safe e bounds globais streaming (`engine="streaming"`) para datasets `> 500 MB`.
- `GrammarBuilder` (`grammar_builder.py`) + `PolarsCompiler` (`polars_compiler.py`) — IR `QueryPlan`/`CompositeQueryPlan`, `StepFilterSpec`, datas relativas (`last_n_months`/`last_n_days`) e consolidação canônica (caixa/diacríticos).
- `StatsDossier` (`stats_dossier.py`) — estatísticas descritivas, concentração com `scope_note`, OLS/$R^2$ e Pearson + `spurious_risk`.
- `ChartMapper` (`chart_mapper.py`) — mapeamento Grammar-of-Graphics para 12 tipos Plotly e ordenação temporal determinística.
- `ArtifactStore` (`artifact_store.py`) — escrita atômica e snapshots isolados.
- `MemoryEngine` (`memory_engine.py`) — FAISS (`all-MiniLM-L6-v2`, 384d).

### 3. Frontend (`frontend/`)
- Next.js `16.0.8` + React `19.2.1` + Tailwind CSS `4` + Plotly.js `3.3.0`.
- `ChartRenderer.tsx` com `buildPlotlySpec` cobrindo os 12 tipos de gráfico.
- Conformidade WCAG AA (contraste ≥ 4.5:1, `aria-label`, alvos ≥ 44px) e navegação responsiva com drawer móvel.
- Suíte Playwright E2E (`frontend/tests-e2e/a11y-theme.spec.ts`, `analysis-flow.spec.ts`).

### 4. Operação & Launchers (`scripts/`)
- `launch_the_council.bat`, `stop_the_council.bat`, `start_llama_council.ps1`.

---

## Evidências de Verificação

| Verificação | Resultado | Referência |
| :--- | :--- | :--- |
| Suíte Offline (`pytest`, `THX01_ENABLED=0`) | **73 passed** (`0` falhas) | `CHANGELOG.md` |
| Lint Backend (`ruff check --select F,E9,B`) | **0 erros** | `CHANGELOG.md` |
| Frontend TypeScript + Build (`tsc --noEmit` + `npm run build`) | **0 erros**, bundle `.next` gerado | `CHANGELOG.md` |
| Benchmark IR (`MiniCPM5-15B-A2.5B-IQ4_XS`) | **24/25 (96,0%)**, Schema **100%**, Det. **5/5** | `backend/benchmark_ir_comparison.md` |
| Benchmark Confiabilidade 8 Eixos (`k=3`) | **8/8 PASS**, Grounding **15/15**, `Pass^3=True` | `backend/benchmark_reliability_report.md` |
| Bateria 10 Tipos de Gráfico (ao vivo + PNGs) | **10/10 (100,0%) PASS**, `p50=11,83s` | `backend/benchmark_charts_10_report.md` |
