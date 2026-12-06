# The Council 2.0

**The Council 2.0** é uma plataforma autônoma de análise de dados baseada na arquitetura **"Semantic Orchestra, Deterministic Execution"**. O sistema combina orquestração multi-agente em **LangGraph**, compilação de IR relacional tipado (`QueryPlan` / `CompositeQueryPlan`) em **Polars**, roteamento leve em CPU via **THX-01**, inferência local estruturada em **`llama-server.exe` (`llama.cpp`)** e visualização interativa em **Plotly.js** com suporte nativo a **12 tipos de gráfico**.

---

## Arquitetura Geral

```mermaid
graph TD
    UI["Frontend: Next.js 16 + React 19 + Plotly.js 3.3"] <--> API["Backend: FastAPI"]
    API <--> LG["Orquestrador: LangGraph + AsyncSqliteSaver"]

    subgraph "The Council (Agentes + Reflexão)"
        LG <--> Router["Router Agent"]
        LG <--> Analyst["Analyst Agent (IR + Verbalização)"]
        Analyst --> Reflection["Reflection Node (Anti-vazamento JSON)"]
        LG <--> Designer["Designer Agent (12 Tipos Plotly)"]
        LG <--> Librarian["Librarian Agent (RAG FAISS)"]
        LG <--> Reporting["Reporting Agent (Relatórios Executivos)"]
        LG <--> General["General Agent"]
    end

    subgraph "Motores Determinísticos & Inferência"
        Router -.-> DEc["DecisionEngine (THX-01 CPU + Poda <2ms)"]
        Analyst <--> DEc
        Analyst <--> LLM["LlamaCppClient (llama-server.exe / JSON-Schema & GBNF)"]
        Analyst <--> PC["PolarsCompiler (QueryPlan / CompositeQueryPlan)"]
        PC <--> DE["DataEngine + SemanticEngine (Polars LazyFrame)"]
        PC --> SD["StatsDossier"]
        PC --> CM["ChartMapper (Grammar-of-Graphics)"]
        Analyst --> AS["ArtifactStore"]
        Reporting <--> AS
        Designer <--> CM
        Librarian <--> ME["MemoryEngine (FAISS)"]
    end
```

---

## Principais Capacidades

- **IR Relacional Tipado (`QueryPlan` & `CompositeQueryPlan`)**: substitui geração de SQL/código livre por planos estruturados validados por JSON Schema/GBNF e compilados diretamente em `pl.LazyFrame`, incluindo subqueries dependentes (`StepFilterSpec`), janelas temporais relativas (`last_n_months`, `last_n_days`), agrupamento canônico (case/diacríticos) e abstenção explícita (`unanswerable_reason`).
- **Camada de Decisão em CPU (`DecisionEngine`)**: usa `doofz/THX-01` em CPU (`0 MB` VRAM) para roteamento e classificação de complexidade/thinking, somado a poda léxica multilíngue de schema (`< 2 ms`) tolerante a typos (`difflib`).
- **Ingestão Universal & Higiene de Dados Sujos (`DataEngine` + `SemanticEngine`)**: normalização automática de cabeçalhos para `snake_case`, limpeza de moedas/sentinelas (`N/A`, `NULL`, `-`, `#N/A`), parsing de formatos mistos de data via `pl.coalesce()` e passada streaming global (`engine="streaming"`) para datasets `> 500 MB` (validado em `Liquor_Sales.csv`, 4,77 GB / 19,6M linhas).
- **12 Tipos de Gráficos Plotly Determinísticos**: `bar`, `horizontal_bar`, `grouped_bar`, `stacked_bar`, `line`, `area`, `pie`, `donut`, `scatter`, `histogram`, `box` e `heatmap`, com ordenação cronológica automática no servidor e guarda Stage B para gráficos de distribuição.
- **Suporte Multilíngue Estrito**: detecção por turno (`PT`, `IT`, `EN`, `ES`, `FR`, `DE`) com remoção prévia de identificadores `snake_case` (`backend/utils/language_utils.py`).
- **Frontend *Enterprise Minimalist Dark* (WCAG AA)**: Next.js 16 + Tailwind CSS 4 + React 19, contraste ≥ 4.5:1, navegação responsiva com drawer móvel e tabela virtualizada.

---

## Benchmarks Verificados

| Bateria | Escopo | Resultado | SLA / Hardware | Relatório |
| :--- | :--- | :--- | :--- | :--- |
| **IR Determinístico** (`MiniCPM5-15B-A2.5B-IQ4_XS`) | 25 questões (Suite A Liquor 10k + Suite B Vendas 100k) | **24/25 (96,0%)**, Schema 1ª tent. **100%**, Determinismo **5/5** | Média `19,56s`, P95 `45,58s`, `4992 MiB` VRAM | [benchmark_ir_comparison.md](backend/benchmark_ir_comparison.md) |
| **Confiabilidade 8 Eixos** (`k=3`, 19 turnos ao vivo) | `Pass^3` PT/IT/EN/Typos, Compound + `step_filters`, Multi-turn, Dirty Data, Grounding, Abstention, SLA | **8/8 PASS**, Grounding **15/15**, `Pass^3 = True` | `p50 = 16,4s`, `p95 = 83,28s`, `0` timeouts | [benchmark_reliability_report.md](backend/benchmark_reliability_report.md) |
| **Verificação de 10 Tipos de Gráfico** | `bar`, `horizontal_bar`, `grouped_bar`, `stacked_bar`, `line`, `area`, `pie`, `scatter`, `histogram`, `box` | **10/10 (100,0%) PASS** + 10 PNGs de auditoria | `p50 = 11,83s`, `p95 = 18,33s`, `0` timeouts | [benchmark_charts_10_report.md](backend/benchmark_charts_10_report.md) |

---

## Estrutura do Projeto

- [`backend/`](backend/) — API FastAPI, grafo LangGraph, agentes, motores Polars/IR/THX-01/FAISS, schemas Pydantic, benchmarks e testes `pytest`.
- [`frontend/`](frontend/) — Aplicação Next.js 16 + React 19 + Plotly.js 3.3 + Playwright E2E.
- [`scripts/`](scripts/) — Launchers de 1 clique (`launch_the_council.bat`, `stop_the_council.bat`) e script do servidor `llama.cpp` (`start_llama_council.ps1`).
- [`docs/`](docs/) — Índice de código, guia de otimização Polars e detalhamento de atualizações.

---

## Inicialização Rápida

### Pré-requisitos
- [uv](https://github.com/astral-sh/uv) (gerenciamento de ambiente e pacotes Python `>= 3.11`)
- [Node.js 20+ & npm](https://nodejs.org/) (frontend Next.js)
- `llama-server.exe` (`llama.cpp`) com modelo GGUF configurado (padrão: `MiniCPM5-15B-A2.5B-IQ4_XS`)

### 1. Inicialização com 1 Clique (Windows)
```bat
scripts\launch_the_council.bat
```
Sobe automaticamente o servidor `llama-server.exe` (`127.0.0.1:8089`), o backend FastAPI (`127.0.0.1:8000`) e o frontend Next.js (`127.0.0.1:3000`), abrindo `http://localhost:3000`. Para encerrar com segurança apenas as portas `8089`, `8000` e `3000`:
```bat
scripts\stop_the_council.bat
```

### 2. Inicialização Manual

1. **Configurar variáveis de ambiente** (copiar `backend/.env.example` para `backend/.env`):
   ```env
   LLAMA_BASE_URL=http://127.0.0.1:8089
   LLAMA_MODEL=MiniCPM5-15B-A2.5B-IQ4_XS
   LLAMA_ENABLE_THINKING=true
   LLAMA_USE_GBNF=0
   LLAMA_TIMEOUT_S=90.0
   REQUEST_TIMEOUT_S=120.0
   PORT=8000
   ```
2. **Iniciar servidor LLM local (`llama.cpp`)**:
   ```powershell
   .\scripts\start_llama_council.ps1
   ```
3. **Iniciar Backend**:
   ```bash
   cd backend
   uv sync
   uv run main.py
   ```
4. **Iniciar Frontend**:
   ```bash
   cd frontend
   npm install
   npm run dev
   ```

---

## Documentação Complementar

- [Arquitetura Técnica](ARCHITECTURE.md)
- [Visão de Produto & Design](PRODUCT.md)
- [Histórico de Alterações (Changelog)](CHANGELOG.md)
- [Documentação do Backend](backend/README.md)
- [Guia de Uso do Backend](backend/USAGE_GUIDE.md)
- [Status de Implementação](backend/IMPLEMENTATION_STATUS.md)
- [Documentação do Frontend](frontend/README.md)
- [Índice de Código](docs/code_index.md)
- [Otimização Polars (Large Datasets)](docs/polars_optimization.md)
- [Detalhamento de Atualizações](docs/UPDATES_DETAIL.md)

---
*The Council 2.0: From Data to Wisdom, Deterministically.*
