# Arquitetura Técnica: The Council 2.0

## Filosofia: "Semantic Orchestra, Deterministic Execution"

O **The Council 2.0** elimina a fragilidade de geração livre de código/SQL por LLMs utilizando um grafo cíclico com estado em **LangGraph** acoplado a um **IR relacional tipado (`QueryPlan` / `CompositeQueryPlan`)**. Os modelos de linguagem atuam exclusivamente em compreensão semântica, planejamento estruturado (via JSON Schema / GBNF) e verbalização ancorada em dados; toda a execução numérica, limpeza de dados, estatística descritiva e mapeamento visual é compilada e executada de forma determinística em **Polars**.

---

## 1. Pilha de Inferência e Decisão

| Camada | Componente | Runtime / Modelo | Função |
| :--- | :--- | :--- | :--- |
| **LLM Estruturado** | `LlamaCppClient` (`backend/engines/llm_engine.py`) | `llama-server.exe` (`llama.cpp b12977`, porta `8089`), padrão `MiniCPM5-15B-A2.5B-IQ4_XS` | Geração estruturada (`response_format` JSON Schema ou `grammar` GBNF), `temperature=0.0`, suporte a `enable_thinking` com remoção de `<think>...</think>`, classificação explícita `TIMEOUT:` vs `CONNECTION_ERROR:`. |
| **Decisão CPU** | `DecisionEngine` (`backend/engines/decision_engine.py`) | `doofz/THX-01` em CPU (`0 MB` VRAM) + scoring léxico `<2ms` | Roteamento de intenção (`route_intent`), classificação single/multi-query e gatilhos de thinking (`classify_query`), verificação de alinhamento e poda multilíngue de colunas tolerante a typos (`difflib` + NFKD). |

---

## 2. Ecossistema Multi-Agente (`backend/agents/`)

| Agente / Nó | Arquivo | Responsabilidade |
| :--- | :--- | :--- |
| **Router** | `router_agent.py` | Detecta idioma (`language_utils.py`), intenção (`reporting > librarian > general > designer > analyst`) via regexes com fronteira de palavra (`\b`) + `DecisionEngine`, e sinaliza `wants_chart`. |
| **Analyst** | `analyst_agent.py` | Conduz o fluxo completo: poda de schema → geração de `QueryPlan` ou `CompositeQueryPlan` → validação Stage A e compilação Polars → guarda Stage B (contra despejos sem agregação em Top-N ou agregação indevida em `box`/`histogram`) → dossiê estatístico → abstenção (`unanswerable_reason`) ou verbalização localizada → registro em `ArtifactStore`. |
| **Reflection** | `workflow/graph.py` | Nó de guarda pós-Analyst (`reflection_retries <= 1`) que bloqueia vazamento de JSON/blocos técnicos na resposta textual sem reexecutar Polars em caso de erro. |
| **Designer** | `designer_agent.py` | Produz `ChartSchema` para os **12 tipos Plotly** usando mapeamento determinístico (`chart_mapper.py`) com validação estrita de colunas e fallback estruturado. |
| **Librarian** | `librarian_agent.py` | Recuperação aumentada por geração (RAG) sobre documentação Polars e base técnica usando `MemoryEngine` (FAISS). |
| **Reporting** | `reporting_agent.py` | Consolida relatórios executivos consumindo amostras e métricas reais persistidas no `ArtifactStore` da sessão. |
| **General** | `general_agent.py` | Conversação geral e orientações no idioma detectado do usuário. |

---

## 3. Motores Core (`backend/engines/`)

### DataEngine & SemanticEngine (`data_engine.py`, `semantic_engine.py`)
- **Ingestão Universal**: leitura de CSV/Parquet com normalização algébrica de cabeçalhos para `snake_case` (transliteração de acentos e deduplicação `_2`, `_3`).
- **Higiene de Dados Sujos**: reconhecimento de sentinelas (`""`, `"N/A"`, `"NULL"`, `"-"`, `"None"`, `"#N/A"`), trim de strings, limpeza segura de símbolos monetários (`R$`, `$`, `€`, `£` com `literal=True`), tolerância numérica e temporal `>= 80%`, e parsing combinado de múltiplos formatos de data via `pl.coalesce()`.
- **Colunas Derivadas**: geração não-destrutiva de dimensões temporais (`ano`, `mes_ano`, `dia_semana_idx`) e `vendas` quando aplicável.
- **Escalabilidade > 500 MB**: cache thread-safe indexado por `(realpath, mtime_ns, size)`; tabelas `<= 500 MB` são materializadas em RAM e arquivos `> 500 MB` usam passada streaming global (`collect(engine="streaming")`) para apurar contagem exata de linhas e bounds globais `[min_date..max_date]`.
- **Segurança SQL**: `execute_sql` bloqueia `read_csv`, `read_parquet`, DDL e multi-statements; `execute_python` foi removido por risco de RCE.

### IR Relacional, Gramática & Compilador Polars (`schemas/query_plan.py`, `grammar_builder.py`, `polars_compiler.py`)
- **`QueryPlan`**: suporta `aggregations` (incluindo `corr` de Pearson), `group_by`, `filters` (incluindo `last_n_months`, `last_n_days`, `is_not_null`, `contains_ci`), `derived_columns`, `having`, `select_columns`, `sort_by`, `limit`, `chart_override`, `normalize_case=True` (no servidor) e `unanswerable_reason`.
- **`CompositeQueryPlan`**: executa de 1 a 4 `NamedQueryStep` em grafo, suportando filtros dependentes entre passos (`StepFilterSpec` / `step_filters`) e comparação determinística de rankings (`RankComparisonSpec` com `overlap_details`).
- **Normalização Canônica**: `_canonical_text_expr` consolida espaços extras, caixa e diacríticos latinos em `group_by` e filtros, eliminando cisão de entidades (ex.: `'Des Moines'` vs `'DES MOINES'`).
- **Validação em 2 Estágios**: Stage A valida schema/tipos/operadores antes da execução; Stage B diagnostica resultados vazios (relaxamento de predicados) e corrige planos analíticos/visuais malformados.

### Dossiê Estatístico & Mapeamento Visual (`stats_dossier.py`, `chart_mapper.py`)
- **`StatsDossier`**: calcula estatísticas univariadas, concentração (`top1_share_pct` / `top3_share_pct` suprimidos quando `truncated_by_limit=True`, com `scope_note`), regressão OLS/$R^2$ e correlação de Pearson com alerta `spurious_risk`.
- **`ChartMapper`**: mapeia deterministicamente `QueryPlan` + `DataFrame` para `ChartSchema` em **12 tipos Plotly**: `bar`, `horizontal_bar`, `grouped_bar`, `stacked_bar`, `line`, `area`, `pie`, `donut`, `scatter`, `histogram`, `box` e `heatmap`, com `sort_dataframe_for_chart()` garantindo ordem cronológica ascendente em séries temporais.

### Persistência e Memória (`artifact_store.py`, `memory_engine.py`)
- **`ArtifactStore`**: escrita atômica via arquivo temporário + `os.replace`, `copy.deepcopy` em snapshots e timestamps ISO-8601 UTC.
- **`MemoryEngine`**: busca vetorial FAISS com embeddings `all-MiniLM-L6-v2` (384 dimensões), carga instantânea e verificação de integridade `ntotal == len(documents)`.

---

## 4. Fluxo do Grafo (`backend/workflow/graph.py`)

```mermaid
flowchart TD
    START([Entrada /chat]) --> Router[router]
    Router -->|analyst| Analyst[analyst]
    Router -->|designer + sem dados| Analyst
    Router -->|designer + com dados| Designer[designer]
    Router -->|librarian| Librarian[librarian]
    Router -->|reporting| Reporting[reporting]
    Router -->|general| General[general]

    Analyst --> Reflection[reflection]
    Reflection -->|vazou JSON & retries <= 1| Analyst
    Reflection -->|wants_chart = True| Designer
    Reflection -->|ok| END([Resposta API])

    Designer --> END
    Librarian --> END
    Reporting --> END
    General --> END
```

---

## 5. Separação de Estado (`AgentState` — `backend/workflow/state.py`)

Para evitar contaminação entre texto conversacional e payloads técnicos ("Prompt Glue"), o estado global do LangGraph separa estritamente:
- **`messages`**: histórico conversacional humano (`HumanMessage` / `AIMessage`), gerenciado por `manage_messages`.
- **`raw_data_context`**: registros tabulares sanitizados (`sanitize_for_json`, `allow_nan=False`) prontos para o `<DataTable />` e `<ChartRenderer />`.
- **`visual_schema`**: contrato tipado `ChartSchema` (`chart_type`, `x_axis`, `y_axis`, `color_by`, `z_axis`, `orientation`, `barmode`, `x_scale`, `y_scale`, `title`).
- **`language`**: idioma detectado no turno (`pt`, `it`, `en`, `es`, `fr`, `de`).
- **`last_turn_summary`**: resumo estruturado preservado entre turnos da mesma sessão (`AsyncSqliteSaver`) para herança e reset de escopo.
- **`wants_chart` / `reflection_retries`**: controle determinístico de roteamento e guarda de reflexão.

---

## 6. Contrato da API (`backend/main.py`)

- `GET /` — status básico do serviço.
- `GET /health` — verificação de saúde do backend e conectividade com `llama-server.exe`.
- `POST /upload` — upload validado de datasets (extensão e sanitização de nome de arquivo) para `UPLOAD_DIR`.
- `POST /chat` — executa o grafo LangGraph sob `asyncio.wait_for(..., timeout=REQUEST_TIMEOUT_S)`, valida `file_path` contra path traversal (`_allowed_data_roots`), sanitiza `visual_data` e retorna `{response, visual_data, visual_config, status}`.
