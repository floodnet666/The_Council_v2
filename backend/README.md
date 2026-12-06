# The Council 2.0 — Backend

Núcleo Python multi-agente de análise de dados determinística com **FastAPI**, **LangGraph**, **Polars IR**, **THX-01 (CPU)**, **FAISS RAG** e **`llama-server.exe` (`llama.cpp`)**.

---

## Visão Geral

- **Orquestração**: `LangGraph` + `AsyncSqliteSaver` (`backend/workflow/graph.py`, `state.py`) com 6 agentes (`router`, `analyst`, `designer`, `librarian`, `reporting`, `general`) e nó `reflection`.
- **Execução Determinística**: `QueryPlan` / `CompositeQueryPlan` compilados diretamente em `pl.LazyFrame` (`polars >= 1.36.1`, `engine="streaming"`).
- **Inferência Local**: `LlamaCppClient` assíncrono (`httpx`) falando com `llama-server.exe` (`MiniCPM5-15B-A2.5B-IQ4_XS` por padrão) via JSON Schema / GBNF.
- **Camada de Decisão em CPU**: `DecisionEngine` (`doofz/THX-01` em CPU, `0 MB` VRAM + poda léxica `<2ms` tolerante a typos).
- **Visualização**: `ChartMapper` + `DesignerAgent` cobrindo **12 tipos de gráfico Plotly** (`bar`, `horizontal_bar`, `grouped_bar`, `stacked_bar`, `line`, `area`, `pie`, `donut`, `scatter`, `histogram`, `box`, `heatmap`).

---

## Inicialização Rápida

### 1. Instalar Dependências (Python `>= 3.11` via `uv`)
```bash
cd backend
uv sync
```

### 2. Configurar `.env`
Copie `.env.example` para `.env` e ajuste se necessário:
```env
LLAMA_BASE_URL=http://127.0.0.1:8089
LLAMA_MODEL=MiniCPM5-15B-A2.5B-IQ4_XS
LLAMA_ENABLE_THINKING=true
LLAMA_USE_GBNF=0
LLAMA_TIMEOUT_S=90.0
REQUEST_TIMEOUT_S=120.0
PORT=8000
DATABASE_URL=the_council.db
UPLOAD_DIR=uploads
ALLOWED_ORIGINS=http://localhost:3000,http://127.0.0.1:3000
```

### 3. Iniciar `llama-server.exe` e Backend
```powershell
# Na raiz do repositório:
.\scripts\start_llama_council.ps1

# Em outro terminal (ou use scripts\launch_the_council.bat):
cd backend
uv run main.py
```
API disponível em `http://127.0.0.1:8000` (`GET /`, `GET /health`, `POST /upload`, `POST /chat`).

---

## Testes & Qualidade

### Suíte Offline (`pytest`, sem necessidade de GPU/servidor LLM)
```bash
cd backend
$env:THX01_ENABLED="0"
uv run pytest tests/test_p0_p1_fixes.py tests/test_polars_ir_engine.py tests/test_llama_engine_and_workflow.py tests/test_relative_dates_and_language.py tests/test_composite_and_decision_engine.py tests/test_dirty_data_and_reliability_suite.py tests/test_chart_10_types_suite.py tests/test_universal_ingestion.py tests/test_data_engine_property.py
```

### Linting
```bash
uvx ruff check --select F,E9,B .
```

### Benchmarks Ao Vivo (requer `llama-server.exe` em `:8089` e backend em `:8000`)
```bash
uv run python scripts/run_ir_model_benchmark.py
uv run python scripts/run_reliability_benchmark.py --k 3
uv run python scripts/run_chart_10_types_benchmark.py
```

---

## Documentação Relacionada

- [Arquitetura Técnica](../ARCHITECTURE.md)
- [Guia de Uso](USAGE_GUIDE.md)
- [Status de Implementação](IMPLEMENTATION_STATUS.md)
- [Índice de Código](../docs/code_index.md)
- [Otimização Polars](../docs/polars_optimization.md)
