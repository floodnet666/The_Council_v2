# Changelog

All notable changes to this project will be documented in this file.

## [2026-12-04 — Lint Zero, Build Produção & Launchers `.bat` na Área de Trabalho]
- **Lint (`ruff --select F,E9,B`) zerado** (backups `*.bak_20261204_105031`):
  - `backend/engines/data_engine.py`: adicionado `strict=False` em `zip(formats, py_formats)` e removida variável morta `file_size = 0`.
  - `backend/engines/polars_compiler.py`, `semantic_engine.py`, `stats_dossier.py`: removidos imports não usados (`date`, `Tuple`, `Optional`, `List`) e `f` espúrio em string sem placeholders.
  - `backend/main.py`: `upload_file` migrado para `Annotated[UploadFile, File(...)]` (corrige `B008`).
  - `backend/utils/logging_config.py`: importado `logger as _base_logger` evitando redefinição `F811`.
- **`backend/tests/test_data_engine_property.py`** (backup `*.bak_20261204_105022`): removidas referências legadas a `PandasSyntaxDetectedError`/`validate_polars_syntax`/`execute_query` e adicionadas verificações de `execute_sql` e segurança; suíte offline completa passou **32/32 em 8.52s**.
- **Frontend Next.js (`frontend/`):** `npx tsc --noEmit` (`0` erros) e `npm run build` concluídos com sucesso (`exit 0`, bundle de produção `.next` gerado).
- **Launchers de 1 clique criados e copiados para a Área de Trabalho:**
  - `scripts/launch_the_council.bat` → `C:\Users\thiag\Desktop\The Council 2.0.bat`: sobe automaticamente `llama-server.exe` (`127.0.0.1:8089` com `MiniCPM5-15B-A2.5B-IQ4_XS`), backend FastAPI (`127.0.0.1:8000`) e frontend Next.js (`127.0.0.1:3000`) e abre `http://localhost:3000`.
  - `scripts/stop_the_council.bat` → `C:\Users\thiag\Desktop\Parar The Council 2.0.bat`: encerra com segurança apenas os processos ouvindo nas portas `8089`, `8000` e `3000`.
- **Teste E2E ao vivo pelo `.bat` da Área de Trabalho (`task-453`):** os 3 serviços responderam **HTTP 200**, fluxo HTTP real `/upload` + `/chat` retornou `status="success"`, `ROWS=5`, `CHART={'chart_type': 'bar', ...}`, `test_e2e_minicpm5_live.py` passou (`1 passed in 118.78s`), e `Parar The Council 2.0.bat` liberou todas as portas (`Remaining listeners: 0`) e VRAM (`398 MiB`).

## [2026-12-04 — Adoção `MiniCPM5-15B-A2.5B-IQ4_XS` & E2E Ao Vivo]
- **Cancelado / Limpo:** encerrado download de `Inkling-2-Mini-UD-IQ4_XS.gguf` (`task-242`) e removido arquivo parcial em `D:\Modelos-\gguf\`.
- **`backend/agents/analyst_agent.py`** (backup `*.bak_20261204_103917`): adicionada regra explícita 9 e exemplo `Ex4` (`op="corr"`, `column_b`, `alias="corr_val"`) em `_IR_SYSTEM_PROMPT` para corrigir a única falha (`A14`) do `MiniCPM5-15B-A2.5B-IQ4_XS`.
- **`backend/.env`** (backup `*.bak_20261204_103917`): substituído `OLLAMA_MODEL`/`OLLAMA_BASE_URL` por `LLAMA_BASE_URL=http://127.0.0.1:8089`, `LLAMA_MODEL=MiniCPM5-15B-A2.5B-IQ4_XS`, `LLAMA_ENABLE_THINKING=true`, `REQUEST_TIMEOUT_S=120.0`.
- **`scripts/start_llama_council.ps1`**: script dedicado para iniciar `D:\Modelos-\llama-cpp-latest\llama-server.exe` (`b12977`) com `D:\Modelos-\gguf\MiniCPM5-15B-A2.5B-IQ4_XS.gguf` (`-ngl 99 --n-cpu-moe 16 -fa on -ctk q8_0 -ctv q8_0 -c 8192 --cache-reuse 256 --jinja --reasoning-format deepseek`).
- **`backend/tests/test_e2e_minicpm5_live.py`**: suíte E2E ao vivo via FastAPI `POST /chat` cobrindo 4 fluxos reais (`A14` Pearson corr, `B02` lucro líquido em 4 status, gráfico de barras determinístico e relatório executivo via `ArtifactStore`).
- **Verificação final:** **25/25 testes passando em 130.46s** (`pytest`, incluindo os 4 fluxos E2E ao vivo contra `MiniCPM5-15B-A2.5B-IQ4_XS` com **4.969 MiB → 5.006 MiB** de VRAM).

## [2026-12-04] — Auditoria EGM + Overhaul Polars IR / GBNF + Migração `llama-server.exe`

### Hipótese Falseável (Self-Harness / AHE)
- **Patologia alvo:** 50/50 divergências em `comparison_report.md` causadas por (1) corrupção silenciosa de dados na ingestão (`DataEngine` / `SemanticEngine`), (2) contradição de dialeto SQL + cegueira para `visual_data` + loop infinito `reflection <-> analyst` e (3) decodificação irrestrita via `ChatOllama` em modelo generalista 2B.
- **Previsão falseável:** Substituir SQL livre por IR relacional tipado (`QueryPlan`) compilado diretamente em `pl.LazyFrame` + gramática GBNF/JSON-Schema em `llama-server.exe` (`llama.cpp b12977`) + correções P0/P1 reduz a taxa de erros de sintaxe/schema na 1ª tentativa para ~0% e elimina 100% das corrupções determinísticas de moeda/data/booleano/cache.

### Removido / Corrigido (P0, P1, P2 — Backups `*.bak_20261204_*` preservados)
- **`backend/engines/data_engine.py`**:
  - *Removido:* método morto com risco de RCE `execute_python()` (`exec(code, {}, loc)`), stubs `execute_query()` / `validate_polars_syntax()` / `PandasSyntaxDetectedError`, e imports ansiosos de `sklearn`/`numpy` no topo; removido `collect(streaming=True)` depreciado (substituído por `collect(engine="streaming")`).
  - *Corrigido:* `.str.replace_all("$", "")` (sem `literal=True`, que anulava valores monetários em regex) alterado para `literal=True` + limpeza segura de `R$`/`€`/`£`/separadores; booleano `"t"`/`"f"` mapeado explicitamente; `_detect_date_format` pontua toda a amostra de 200 linhas em vez de `non_empty[0]`; `_normalize_headers` translitera acentos e deduplica colisões (`_2`, `_3`); `_derive_columns` não sobrescreve colunas existentes e desacopla `vendas` de `date_cols`; cache por `(realpath, mtime_ns, size)` protegido por `threading.Lock` preserva `metadata`, materializa tabelas `<= 500 MB` em RAM e amostra `10.000` linhas em arquivos `> 500 MB`; `execute_sql` bloqueia `read_csv`/`read_parquet`/DDL/multi-statement e sanitiza `NaN`/`Inf`.
  - *Adicionado:* `get_compact_catalog()` e `get_schema_partition()` para prefixo KV estável e compilação dinâmica de gramática.
- **`backend/engines/semantic_engine.py`**:
  - *Corrigido:* fronteiras de palavra (`(?:^|_)...(?:_|$)`) nos padrões `DATE`/`ID`/`CATEGORY` (evitando casar `products`/`units`/`whiskey_brand`); regex numérico aceita moeda e milhares (`is_numeric_string`); detecção de datas exige `>= 80%` com regex ancorada; corrigido operador invertido `<` → `>` em `_check_category`; inteiros de ano (`1900..2100`) não são mais convertidos em `pl.Date` (`1975-07-16`); excluídas strings vazias na detecção booleana; removido bloco inalcançável em `_fallback`.
- **`backend/utils/json_utils.py`**:
  - *Adicionado:* `sanitize_for_json()` convertendo `NaN`/`Inf` → `None`, `Decimal`, `time`, `timedelta`, `bytes` e escalares/arrays NumPy; `safe_json_dumps()` força `allow_nan=False`.
- **`backend/engines/llm_engine.py`**:
  - *Substituído:* `langchain_ollama.ChatOllama` removido do caminho de execução e substituído por `LlamaCppClient` assíncrono (`httpx.AsyncClient` → `llama-server.exe` `/v1/chat/completions`), com `temperature=0.0`, `response_format` (`json_schema`), `grammar` (GBNF), `chat_template_kwargs={"enable_thinking": ...}`, limpeza de blocos `<think>...</think>` e `health_check()`.
- **`backend/agents/router_agent.py`, `analyst_agent.py`, `designer_agent.py`, `librarian_agent.py`, `general_agent.py`, `reporting_agent.py`**:
  - *Corrigido:* eliminado sequestro por substring `"por"` no `RouterAgent` (regexes com `\b` e prioridade `reporting > librarian > general > designer > analyst` com suporte EN+PT); `AnalystAgent` migra para `QueryPlan` IR + `PolarsCompiler` + `compute_statistical_dossier` + verbalização condicionada a `visual_data[:20]` e `dossier` + registro em `artifact_store` + `map_plan_to_chart_schema`; `DesignerAgent` usa mapeamento determinístico antes de fallback estruturado e valida colunas; `ReportingAgent` consome amostras reais do `artifact_store`; removidos `except:` nus.
- **`backend/workflow/state.py`, `backend/workflow/graph.py`, `backend/main.py`, `backend/.env.example`**:
  - *Corrigido:* `manage_messages` só fixa índice `0` se for `SystemMessage`; `reflection_node` limitado a `reflection_retries <= 1` sem reexecutar Polars em erro; `designer_node` lê último `HumanMessage`; `main.py` aplica `asyncio.wait_for(..., timeout=REQUEST_TIMEOUT_S)`, reseta estado transitório por turno, sanitiza `visual_data`, valida `file_path` contra traversal, valida extensão/nome em `/upload`, fecha `aiosqlite` no shutdown e move seed FAISS para `lifespan`.
- **`backend/engines/artifact_store.py`, `backend/engines/memory_engine.py`**:
  - *Corrigido:* timestamp ISO válido (`replace("+00:00", "Z")`), escrita atômica via arquivo temporário + `os.replace`, `copy.deepcopy` em `snapshot()`, `os.makedirs` em `MemoryEngine.save()`, checagem `ntotal == len(documents)`, `page.extract_text() or ""` e `embed_query()`.

### Adicionado (Arquitetura A — IR Polars Tipado & Benchmark)
- `backend/schemas/query_plan.py`: schema Pydantic `QueryPlan` (`aggregations`, `group_by`, `filters`, `derived_columns`, `having`, `select_columns`, `sort_by`, `limit`, `chart_override`).
- `backend/engines/grammar_builder.py`: `build_dataset_json_schema()` e `build_dataset_gbnf()` (regra `root` em linha única, `ws ::= " "?` anti-loop de tabulação).
- `backend/engines/polars_compiler.py`: validador estático Stage A + compilador puro `pl.LazyFrame` + diagnóstico Stage B de relaxamento de predicados em 0 linhas.
- `backend/engines/stats_dossier.py` e `backend/engines/chart_mapper.py`: dossiê estatístico (univariado, concentração, OLS/$R^2$, Pearson + `spurious_risk`) e mapeador Grammar-of-Graphics determinísticos.
- `backend/tests/test_p0_p1_fixes.py`, `backend/tests/test_polars_ir_engine.py`, `backend/tests/test_llama_engine_and_workflow.py`: 18 novos testes TDD (**24/24 passando em 6.46s** na suíte consolidada).
- `backend/scripts/run_ir_model_benchmark.py`: harness determinístico de 25 questões sobre oráculos Polars reais (`Liquor_Sales_10k.csv` e `vendas_complexas_100k.csv`).
  - `LFM3-1.7B-Q4_K_M` (`llama.cpp b12977` + GBNF, `enable_thinking=False`): **7/25 (28.0%)** (5/15 Suite A, 2/10 Suite B), **100.0%** schema válido na 1ª tentativa, **1.21s** latência média, **148.54 tok/s**, **1903 MiB** pico VRAM.
  - `Mellum2.1-12B-A2.5B-Thinking-MXFP4` (`llama.cpp b12977`, `--n-cpu-moe 12`, `--reasoning-format deepseek`): **21/25 (84.0%)** (**11/15** Suite A, **10/10** Suite B), **96.0%** schema válido na 1ª tentativa, **4/5** determinismo, **35.72s / 77.55s** latência média/P95, **36.63 tok/s**, **5070 MiB** pico VRAM (`benchmark_ir_comparison.md`).
  - `MiniCPM5-15B-A2.5B-IQ4_XS` (`llama.cpp b12977`, `--n-cpu-moe 16`, `--reasoning-format deepseek`): **24/25 (96.0%)** (**14/15** Suite A, **10/10** Suite B), **100.0%** schema válido na 1ª tentativa, **5/5** determinismo, **19.56s / 45.58s** latência média/P95, **31.2 tok/s**, **4992 MiB** pico VRAM (`benchmark_ir_comparison.md`).
- **`backend/agents/analyst_agent.py`**: refinadas regras 7–9 de `_IR_SYSTEM_PROMPT` após análise de erros do `Mellum2.1` (distinção explícita `eq` vs `contains_ci` e `n_unique` vs `count`).

## [Unreleased] - 2026-07-04

### Adicionado / Alterado (Universal Ingestion Robustness)
- **`backend/engines/data_engine.py`**:
  - Implementado o método `_normalize_headers` invocando a sanitização algébrica universal de cabeçalhos logo após a leitura inicial em `_read_file` no fluxo `load_data`. Converte qualquer nome caótico (`Category Name`, `Sale (Dollars)`) para identificadores SQL canônicos (`snake_case`), impedindo falhas de parser no compilador Polars SQL (`sqlparser-rs`).
- **`backend/agents/analyst_agent.py`**:
  - Atualizadas as diretrizes de prompt (`SQL GUIDELINES`) com instrução explícita sobre a normalização dos cabeçalhos, instruindo o LLM a referenciar exatamente os nomes sanitizados expostos no `Dataset Schema`.
- **`backend/tests/test_universal_ingestion.py`**:
  - Criado teste automatizado sob protocolo TDD validando a conversão de cabeçalhos complexos e execução pura de SQL no `DataEngine`.

### Adicionado / Alterado (Impeccable Audit P0 & P1 Remediation)
- **`frontend/app/globals.css` [P0]**:
  - Adicionado token semântico `--color-neon-blue: #38bdf8;` ao bloco `:root` para corrigir falha silenciosa de renderização de botões e indicadores de estado ativos no tema escuro.
  - Harmonizada a declaração tipográfica do `body` para utilizar `var(--font-geist-sans)` provida pelo Next Font.
- **`frontend/components/ChatInterface.tsx` [P1]**:
  - *Contraste WCAG AA*: Substituídos `placeholder-gray-600` e `text-zinc-500` por `placeholder-zinc-400` e `text-zinc-400`, elevando o contraste contra o fundo `#0a0a0a` para ≥ 4.5:1.
  - *Acessibilidade*: Adicionados `aria-label="Anexar dataset CSV ou Parquet"`, `aria-label="Enviar mensagem ao The Council"` e `aria-label="Campo de digitação de mensagem"`.
  - *Ergonomia*: Ajustadas as dimensões de clique/toque dos botões de ação para o mínimo de `min-w-[44px] min-h-[44px]`.
- **`frontend/components/DataTable.tsx` [P1]**:
  - *Contraste WCAG AA*: Alterada a cor da nota informativa de paginação de `text-gray-500` para `text-zinc-400`.
- **`frontend/app/page.tsx` [P1]**:
  - *Navegação Móvel*: Componente convertido em Client Component com estado reativo `isMobileNavOpen`. Adicionado botão de gatilho móvel no cabeçalho e painel lateral suspenso (*drawer*) visível em `< md`, restaurando acesso de smartphones ao histórico e criação de novas sessões.
- **`frontend/playwright.config.ts`**:
  - Adicionado bloco `webServer` para gerenciar a inicialização automática do Next.js nos testes de aceitação visual e estrutural.

### Adicionado (Impeccable & Design Strategy)
- **`PRODUCT.md`**: Criado arquivo estratégico canônico na raiz do projeto com o registro `product`, definindo audiência analítica ("Dark-Data"), personalidade *Enterprise Minimalist Dark* e anti-padrões rigorosos contra ruído visual e alucinação analítica.


## [2026-06-05]

### Refactoring & Zero Bloat
- **Cyclomatic Complexity Reduction**: 
  - `SemanticEngine._infer_single_column` refactored into private helper methods (`_check_date`, `_check_id`, etc.), reducing CC from 59 to 24.
  - `DataEngine.load_data` decoupled into `_read_file`, `_apply_casting_plan`, and `_derive_columns`, reducing CC from 35 to max 14.
- **Backend Linting**: Applied `uvx ruff check --fix .` across the backend, resolving 100+ structural linting issues, fixing unused imports and unused variables.
- **Frontend Strict Typing**: Removed implicit/explicit `any` types in `ChartRenderer.tsx`, `DataTable.tsx`, and `ChatInterface.tsx` in favor of `Record<string, unknown>` and concrete interfaces. Fixed a React Hooks rule violation (`useMemo` before early return) in `ChartRenderer.tsx`.

### Added
- Adicionado script de teste E2E `backend/tests/test_api_e2e_gemma.py` construído para validar estritamente o `hf.co/mradermacher/gemma-4-E2B-it-uncensored-GGUF:Q8_0`. Garante que operações semânticas do Polars não sofram alucinações de Pandas.
- Adicionado teste complementar de geração visual `test_gemma_designer_chart_generation` provando que o LLM não envia bibliotecas gráficas imperativas (Matplotlib/Seaborn).

### Changed
- **Default LLM Engine**: O modelo default de todo o ecossistema mudou. `qwen2.5:1.5b` foi removido das definições base e substituído pelo `hf.co/mradermacher/gemma-4-E2B-it-uncensored-GGUF:Q8_0` (`backend/.env.example`, `backend/engines/llm_engine.py`).
- **Documentação**: `README.md`, `backend/README.md` e `backend/IMPLEMENTATION_STATUS.md` atualizados com as novas instruções de pull via ollama (`ollama run ...`).

### Fixed
- **`QueryEngine.execute_deterministic_operation`**: 
  - *Bug:* Se o LLM alucinasse `null` (None) para atributos opcionais (`limit`, `sort_descending`), o Pydantic propagava o nulo e o Polars estourava `TypeError` em `sort(descending=None)`.
  - *Fix (Zero Bloat):* Adicionados fallbacks idiomáticos nativos antes da cadeia de invocação: `descending = True if operation.sort_descending is None else operation.sort_descending`.
- **`DesignerAgent.run`**: 
  - *Fix:* Roteado para extração nativa direta e limpa do cache do Polars LazyFrame `self.data_engine.df.head(3).collect().to_dicts()`.

### Arquitetura (XP/TDD) & Zero Bloat
- **Sincronia Frontend/Backend de Gráficos**: Refatorado o grafo de estados do LangGraph (`backend/workflow/graph.py`, `state.py`). Pedidos de gráficos (intent `designer`) agora roteiam obrigatoriamente pelo `AnalystAgent` (engine matemática Polars) definindo a flag `wants_chart = True`. Após a análise estrutural, o supervisor roteia para o `DesignerAgent`. Isso injeta `visual_data` e `visual_config` na API, ativando corretamente o `<ChartRenderer />` no Frontend (React).
- **Limpeza Central (Zero Bloat)**: Removidos arquivos de logs soltos (`test_out.txt`, `full_diff.txt`, `.tsv`, `.csv` temporários). Scripts de debug e validação rápida movidos de raiz para a nova pasta utilitária `scripts/debug_tools/`.
- **Impurezas de Importação**: Removida a importação dupla de `create_graph` no `backend/main.py`. (A duplicidade do `DataEngine` no `graph.py` já havia sido expurgada durante a remoção do `PandasSyntaxDetectedError`).

### Adicionado (Data Profiling & BI Semântico)
- **`engines/data_engine.py`**:
  - Adicionado Profiling Semântico para colunas Categóricas e Strings (`string_profiles`) limitadas a 20 valores únicos. Isso provê à LLM a capacidade de mapear agrupamentos temporais ou lógicos não-nativos (ex: nomes de meses em texto) substituindo o uso falho de funções de datas em Strings.
- **`agents/analyst_agent.py`**:
  - Adicionado Self-Healing loop dinâmico (MAX_RETRIES=2) para interceptar o erro de exceção de parser `sqlparser-rs` do Polars e forçar a correção ANSI da query pela LLM em runtime.
  - O prompt da LLM foi ajustado com diretrizes de "CRITICAL BI LOGIC" estritas, coibindo `SUM()` em campos Boleanos, orientando o uso do `COUNT(*)` filtrado e proibindo matemática temporal baseada no `CURRENT_DATE`. Alias obrigatórios (`AS`) implementados no exemplo analítico para resolver o crash de duplicidade nativo do Polars SQL.

---

## [2026-12-04] — Fix Top-N Unaggregated Dump, Global Streaming Date Bounds & Strict Multilingual Adherence

### Diagnóstico (Evidência Verificada em Runtime)
- Inspeção de `backend/the_council.db` para `"top3 produto no ultimo semestre por quantidade de vendas "` revelou emissão de `QueryPlan` sem agregação (`group_by=[]`, `aggregations=[]`, `limit=None`, filtro `date == '2017-10-18'`), retornando 5.000 linhas brutas × 27 colunas (1.000 truncadas na tabela).
- Em `Liquor_Sales.csv` (4,77 GB, 19.666.763 linhas), `DataEngine._build_profiles_and_catalog` lia apenas `limit(10000)`, truncando o catálogo de datas para `[2012-01-03..2017-10-18]` quando o intervalo global real é `[2012-01-03..2020-09-30]`.
- `backend/main.py` fixava `"language": "en"` e `AnalystAgent.run()` enviava `summary_prompt` em inglês com `enable_thinking=False`, fazendo o LLM responder em inglês mesmo a perguntas em português/italiano.

### Alterações Cirúrgicas
- **Adicionado `backend/utils/language_utils.py`**:
  - `detect_language(text)` (`pt`, `it`, `en`, `es`, `fr`, `de`) com remoção prévia de identificadores `snake_case` (para que nomes de colunas em inglês como `bottles_sold` não enviesem a detecção).
  - `build_analyst_verbalization_prompts`, `format_chart_description` e `get_localized_text` com bloqueio explícito no idioma detectado.
- **Modificado `backend/schemas/query_plan.py`** (*backup `query_plan.py.bak_20261204_165942`*):
  - **Adicionado** `"last_n_months"` e `"last_n_days"` ao `Literal` de `FilterSpec.op`; atualizada descrição de `FilterSpec.value`.
- **Modificado `backend/engines/grammar_builder.py`** (*backup `grammar_builder.py.bak_20261204_165942`*):
  - **Adicionado** `"last_n_months"` e `"last_n_days"` em `build_dataset_json_schema` (`op.enum`) e `build_dataset_gbnf` (`filter-op`).
- **Modificado `backend/engines/polars_compiler.py`** (*backup `polars_compiler.py.bak_20261204_165942`*):
  - **Adicionado** validação de tipo/valor (`_DATE_DTYPES`, inteiro `>= 1`) para `last_n_months`/`last_n_days` em `validate_plan()`, pré-cálculo via streaming `pl.col(c).max().dt.offset_by(...)` em `execute()` (tratando colunas inteiramente nulas) e suporte em `_compile_filter()` + `_diagnose_zero_rows()`.
- **Modificado `backend/engines/data_engine.py`** (*backup `data_engine.py.bak_20261204_165942`*):
  - **Removido** `row_count = "Large Dataset (>500MB, profiled on 10k sample)"` e limites min/max de data vindos apenas da amostra de 10k em arquivos `> 500 MB`.
  - **Adicionado** passada streaming global (`pl.len()`, `min()`, `max()` em colunas `Date`/`Datetime`) em `_build_profiles_and_catalog()`, atualizando também o intervalo da coluna derivada `ano`.
- **Modificado `backend/agents/analyst_agent.py`** (*backup `analyst_agent.py.bak_20261204_165942`*):
  - **Adicionado** Regra 10 reforçada, Regra 11 (`last_n_months`/`last_n_days`), `Ex5` no `_IR_SYSTEM_PROMPT`, guarda Stage B `_detect_unaggregated_analytical_dump()` para acionar 1 reparo dirigido quando queries analíticas/Top-N omitirem agregação/limite, e verbalização localizada via `build_analyst_verbalization_prompts` com `language: Optional[str]`.
- **Modificados `backend/main.py`, `backend/workflow/graph.py`, `backend/agents/designer_agent.py`, `backend/agents/general_agent.py`, `backend/agents/librarian_agent.py`, `backend/agents/reporting_agent.py`** (*backups `*.bak_20261204_165942`*):
  - **Removido** `"language": "en"` fixo em `main.py` e textos fixos de idioma único em prompts/respostas.
  - **Adicionado** detecção por turno via `detect_language()` em `main.py` e `router_node`, propagando `language` para todos os nós/agentes.
- **Adicionado `backend/tests/test_relative_dates_and_language.py`**:
  - Suíte TDD cobrindo detecção multilíngue (PT/IT/EN/ES/FR/DE com colunas `snake_case`), localização de prompts/gráficos, `last_n_months`/`last_n_days` em `pl.Date`/`pl.Datetime`/nulos, guarda Stage B e catálogo global `>500 MB`.

### Hipótese Falseável (Self-Harness / AHE)
- **Hipótese**: Ao fornecer operadores temporais relativos (`last_n_months`/`last_n_days`), bounds globais de data no catálogo e guarda Stage B contra despejos sem agregação — somados à detecção de idioma com remoção prévia de identificadores `snake_case` e prompts localizados no idioma-alvo —, consultas Top-N com janelas relativas em datasets grandes (`>500 MB`) deixam de retornar dumps brutos de 5.000 linhas com datas truncadas e respostas em inglês, passando a convergir para o oráculo exato do Polars no idioma da pergunta em PT-BR e Italiano.
- **Verificação**: `uv run pytest tests/...` (46 passed em 6.85s), `ruff check --select F,E9,B` (0 erros) e teste E2E ao vivo via `POST /chat` em `Liquor_Sales.csv` para PT-BR (`24.11s`) e Italiano (`20.56s`), ambos retornando 3 linhas idênticas ao oráculo Polars (`Fireball Cinnamon Whiskey: 1.373.346`, `Titos Handmade Vodka: 674.857`, `Black Velvet: 657.794`) nos respectivos idiomas.

---

## [2026-12-04] — `DecisionEngine` (`THX-01` CPU + Poda Semântica `<2ms`), `CompositeQueryPlan` Multi-Subquery & Verificação `15/15`

### Achados Empíricos que Motivaram as Mudanças
- Benchmark ao vivo Baseline (`run_fire_test_15x.py`, `Liquor_Sales.csv`, 19.666.763 linhas): Turno 1 obteve `8/8` (`100%`), porém Turno 2 composto (*"O top 5 produtos mais vendidos correspondem aos top5 com maior valor de vendas? Qual a melhor cidade?"*) atingiu `0/7` por `LlamaCppClient ReadTimeout` (`90s`) -> corte FastAPI (`120s`), além de cisão case-sensitive em `city` (`'Des Moines'` `$183,37M` + `'DES MOINES'` `$143,46M` = `$326,83M`), falácia `"100% do período"` pós-`LIMIT` no `stats_dossier` e vazamento de `"spurious_risk"`.
- Micro-benchmark CPU do `doofz/THX-01` (`D:\Modelos-\thx01`, `device='cpu'`, `0 MB VRAM`): carga `16,72s`, `route_intent` `0,144s`, `classify_query` `0,283s`; por outro lado, `all-27-noul` levou `33,8s–34,4s` e `shortlist+12-noul` levou `7,3s–8,3s` descartando `bottles_sold`, `date` e `city`. Por isso, `THX-01` foi mantido nas decisões single-pass (`classify_query`, `route_intent`, `verify_result_alignment`) e a poda de schema foi migrada para scoring lexical multilíngue `<2ms` com tags de desambiguação.

### Alterações Cirúrgicas (Backups `*.bak_20261204_175217` e `*.bak_20261204_180807`)
- **Adicionado `backend/engines/decision_engine.py`**:
  - `DecisionEngine`: camada CPU com `doofz/THX-01` (`classify_query` via `choice` single/multi-query + thresholds calibrados `needs_thinking >= 0.92`, `inherits_previous_scope >= 0.85`; `route_intent`; `verify_result_alignment`) e `select_relevant_columns()` (`<2ms`, mínimo de 2 métricas numéricas não-ID, inclusão obrigatória de coluna temporal em pistas de tempo e tags `[total revenue/sales value]`, `[unit price/cost per bottle, NOT total revenue]`, `[quantity/units sold]`, `[package size/spec, NOT quantity sold]`).
- **Modificados `backend/schemas/query_plan.py` e `backend/engines/grammar_builder.py`**:
  - **Adicionados** `QueryPlan.normalize_case` (`default=True`), `NamedQueryStep`, `RankComparisonSpec`, `CompositeQueryPlan` (`steps: 1..4`) e `build_composite_json_schema()`.
- **Modificado `backend/engines/polars_compiler.py`**:
  - **Adicionado** suporte em `execute()` para agrupamento normalizado (`strip_chars().to_uppercase()` preservando label original via `.drop_nulls().first()`) quando `normalize_case=True`, e `execute_composite()` com `overlap_details` determinísticos por entidade para evitar troca de valores entre itens na verbalização.
- **Modificado `backend/engines/stats_dossier.py`**:
  - **Removida** emissão de `top1_share_pct` e `top3_share_pct` quando `truncated_by_limit=True`; **adicionado** `dossier["scope_note"]`.
- **Modificado `backend/engines/llm_engine.py`**:
  - **Adicionada** classificação explícita de exceções em `generate_structured()` (`TIMEOUT:` vs `CONNECTION_ERROR:`).
- **Modificado `backend/utils/language_utils.py`**:
  - **Alterado** `build_analyst_verbalization_prompts()`: regra de `spurious_risk` injetada apenas quando `has_correlation=True`; regras específicas para `is_composite=True` e proibição de mistura com palavras em inglês ou extrapolação de `100%` quando truncado.
- **Modificados `backend/agents/analyst_agent.py`, `backend/agents/router_agent.py`, `backend/workflow/state.py`, `backend/workflow/graph.py`, `backend/main.py`, `backend/pyproject.toml`, `backend/.env`**:
  - Instalados `thx01==1.0.0` e `hf_xet==1.2.0`; `.env` configurado com `HF_HOME=D:\Modelos-\hf_cache`, `THX01_MODEL_ID=D:\Modelos-\thx01`, `THX01_DEVICE=cpu`.
  - Pré-aquecimento do `THX-01` em CPU no `lifespan` de `main.py`; `last_turn_summary` em `AgentState` preservado entre turnos do mesmo `session_id`; fail-fast em `CONNECTION_ERROR:` e fallback para `enable_thinking=False` em `TIMEOUT:` em `AnalystAgent`; `max_tokens=2048` com thinking para evitar estouro de 90s.
- **Adicionado `backend/tests/test_composite_and_decision_engine.py`**:
  - Testes TDD cobrindo `CompositeQueryPlan`, consolidação `'Des Moines'/'DES MOINES'`, schema pruning Q1/Q2 PT/EN, `DecisionEngine` com `# MOCK`, `stats_dossier` pós-`LIMIT`, limpeza de `spurious_risk`, fail-fast e timeout fallback.

### Hipótese Falseável (Self-Harness / AHE) & Evidência Final
- **Hipótese**: Ao decompor perguntas compostas via `CompositeQueryPlan` + normalização de caixa em `group_by` + poda `<2ms` com tags de desambiguação e orçamento calibrado via `THX-01` em CPU, consultas multi-pergunta em bases largas (`>25` colunas) deixam de causar timeouts por conflito de schema/thinking e cisão case-sensitive, atingindo `15/15` cross-língua (PT/IT/EN) com `0` erros e `1` único `data_hash`.
- **Evidência Executada**:
  - `pytest` (10 módulos offline com `THX01_ENABLED=0`): **51 passed em 7,74s**; `ruff check --select F,E9,B`: **0 erros**.
  - Bateria ao vivo `15×` (`task-900`, `Liquor_Sales.csv`, 30 turnos PT/IT/EN): Turno 1 **15/15 (100%)** exato (`11,52s–15,72s`, média `13,48s`, `unique_plan_hashes=1`, `unique_data_hashes=1`), Turno 2 **15/15 (100%)** `full_pass` (`40,82s–59,81s`, média `54,24s`, `unique_data_hashes=1`, `DES MOINES = 326.826.049,06`), aderência de idioma **30/30 (100%)**, `0` timeouts e `0` falhas.


---

## [2026-12-04] — Robustez a Dados Sujos, Decomposição Dependente (`StepFilterSpec`), Abstenção e Benchmark Permanente 8 Eixos (`8/8`)

### Achados Empíricos que Motivaram as Mudanças
- Usuário aprovou as propostas de `fire_test_15x_report.md`: decomposição dependente entre tarefas, abstenção explícita para perguntas irrespondíveis, robustez a dados sujos (células vazias, sentinelas, números/datas inválidos, espaços extras, maiúsculas/minúsculas e acentuação) e o benchmark permanente de precisão/confiabilidade em 8 eixos.
- A 1ª execução ao vivo do benchmark (`run_reliability_benchmark.py --k 3`) expôs 4 desvios concretos + 1 lacuna de filtro na 2ª rodada:
  1. `main.py` (`_allowed_data_roots`) listava `../tests/datasets` em vez de `backend/tests/datasets`, retornando HTTP `400` para `dirty_sales_trap.csv`.
  2. `build_dataset_json_schema()` expunha `"normalize_case"` no JSON Schema estrito, permitindo que `MiniCPM5` emitisse `"normalize_case": false` no turno `A3 T3_reset` (`Des Moines` caiu para `$183,37M` em vez de `$326,83M`).
  3. Typos como `"top3 prodto no ultmo semstre por quantidde de vend"` escapavam das regexes exatas de `_CONCEPT_RULES`, descartando `item_description` e `bottles_sold` na poda.
  4. `verify_grounded_response()` em `benchmark_evaluators.py` não computava `mean`, `median`, `min`, `max` e `max - min` sobre `visual_data`, marcando falsamente médias/diferenças corretas em Italiano como não ancoradas; além disso, sem regra explícita de `op='is_not_null'` para células vazias em `_IR_SYSTEM_PROMPT`, `A4 DirtyData` incluiu o bucket `null` (`$400.00`).

### Alterações Cirúrgicas (Backups `*.bak_20261204_190936`, `*.bak_20261204_191932`, `*.bak_20261204_193019`)
- **Modificado `backend/engines/semantic_engine.py`**:
  - Adicionada tolerância numérica `>= 80%` (alinhada à regra de datas `>= 80%`) para evitar rebaixamento de colunas numéricas para `TEXT` por células espúrias como `"erro"`.
- **Modificado `backend/engines/data_engine.py`**:
  - Adicionados `_DIRTY_NULL_VALUES` (`""`, `"N/A"`, `"NULL"`, `"-"`, `"None"`, `"#N/A"` etc.), limpeza/trim em strings/categóricas antes do cast e parsing combinado de formatos mistos de data via `pl.coalesce()`.
- **Modificados `backend/schemas/query_plan.py`, `backend/engines/grammar_builder.py`, `backend/engines/polars_compiler.py`**:
  - **Adicionados** `StepFilterSpec` (`step_filters` em `NamedQueryStep`), `unanswerable_reason` (`QueryPlan` e `CompositeQueryPlan`), `_canonical_text_expr` (normalização Polars de espaços, caixa e diacríticos latinos para `group_by` e filtros `eq`/`contains_ci`) e resolução em grafo no `execute_composite()`.
  - **Removido** `"normalize_case"` de `build_dataset_json_schema()` (mantendo `QueryPlan.normalize_case = True` como padrão no servidor).
- **Modificados `backend/main.py` e `backend/engines/decision_engine.py`**:
  - **Adicionado** `os.path.realpath(os.path.join(base_dir, "tests", "datasets"))` em `_allowed_data_roots()`.
  - **Adicionados** gatilhos dependentes (`para os top`, `for the top`, `per i top`, `entre os top`) em `_COMPOUND_CUE_RE` e matching fuzzy tolerante a typos (`difflib.get_close_matches` + dobramento de acentos NFKD) em `select_relevant_columns()`.
- **Modificados `backend/agents/analyst_agent.py` e `backend/utils/language_utils.py`**:
  - **Adicionado** tratamento de abstenção `unanswerable_reason` com `get_localized_text(..., "unanswerable_response")`.
  - **Removido** `"normalize_case":true` do exemplo `ExC1` e adicionada Regra 6 explícita no `_IR_SYSTEM_PROMPT` para emitir `op='is_not_null'` ao excluir células vazias/nulas.
- **Adicionados `backend/tests/datasets/dirty_sales_trap.csv`, `backend/utils/benchmark_evaluators.py`, `backend/scripts/run_reliability_benchmark.py`, `backend/tests/test_dirty_data_and_reliability_suite.py` e atualizado `backend/tests/test_composite_and_decision_engine.py`**:
  - Avaliadores determinísticos (`verify_grounded_response` com `mean`/`median`/`min`/`max`/`range`, detecção de falácia `100%` e `spurious_risk`, `compute_pass_k`), fixture suja de 9 linhas e suíte ao vivo de 8 eixos (`k=3`).

### Hipótese Falseável (Self-Harness / AHE) & Evidência Final
- **Hipótese**: Ao combinar ingestão tolerante a sentinelas/formatos mistos (`DataEngine`/`SemanticEngine`), consolidação canônica semântica/diacrítica no servidor (fora do JSON Schema mutável pelo LLM), decomposição dependente via `StepFilterSpec`, abstenção estruturada (`unanswerable_reason`) e poda léxica com tolerância a typos via `difflib`, o sistema elimina fragmentação por sujeira de dados, quedas por erros de digitação e alucinações em colunas ausentes, atingindo aprovação integral nos 8 eixos com `Pass^3 = True` e zero timeouts.
- **Evidência Executada**:
  - `pytest` (11 módulos offline com `THX01_ENABLED=0`, `task-1053`): **57 passed em 27,48s**; `uvx ruff check --select F,E9,B`: **All checks passed (0 erros)**.
  - Benchmark ao vivo `run_reliability_benchmark.py --k 3` (`task-1070`, 19 turnos ao vivo, serviços `8089` e `8000` HTTP `200`):
    - **Eixos 1 e 7 (`Pass^3` + Typos + Cross-Lingual)**: `unique_data_hashes=1` — `pt`: `3/3`, `it`: `3/3`, `en`: `3/3`, `pt_typo`: `3/3` (`Pass@1=True`, `Pass^3=True`).
    - **Eixo 2 (`Compound + step_filters`)**: `compound=True` (`83,28s`), `dependent_step_filters=True` (`27,12s`).
    - **Eixo 3 (`Multi-Turn Inheritance & Reset`)**: `T1=True`, `T2_inherit=True` (`42,76s`), `T3_reset=True` (`23,17s`).
    - **Eixo 4 (`Dirty-Data Hygiene`)**: `pass=True`, `observed=[2100.5, 2450.0]` (`7,32s`).
    - **Eixo 5 (`Automated Grounding`)**: `15/15` clean.
    - **Eixo 6 (`Adversarial Abstention`)**: `pass=True` (`4,68s`).
    - **Eixo 8 (`SLA`)**: `p50=16,4s`, `p95=83,28s`, `max=83,28s`, `timeouts=0`.


---

## [2026-12-04] — Expansão de Gráficos (4 → 12 Tipos Plotly) & Bateria Verificada de 10 Tipos (`10/10`)

### Diagnóstico Inicial & Achado na 1ª Execução Ao Vivo
- O contrato anterior (`QueryPlan.chart_override`, `ChartSchema`, `grammar_builder.py`, `chart_mapper.py` e `ChartRenderer.tsx`) suportava apenas 4 tipos (`bar`, `line`, `pie`, `scatter`) sem `color_by`, `z_axis`, `orientation`, `barmode` ou metadados de escala (`x_scale`, `y_scale`), além de passar `type: "line"` direto para o Plotly.js em vez de `type: "scatter", mode: "lines+markers"`.
- A 1ª execução ao vivo da bateria de 10 tipos (`task-1174`) atingiu **9/10**, expondo uma falha real em `10_box`: ao ler `"por region"`, o LLM agregou `units_sold` em médias (`4` linhas) em vez de retornar as `120` linhas brutas necessárias para o cálculo dos quartis/outliers do boxplot.

### Alterações Cirúrgicas (Backups `*.bak_20261204_225945`, `decision_engine.py.bak_20261204_230212`, `analyst_agent.py.bak_20261204_230724`)
- **Modificados `backend/schemas/query_plan.py`, `backend/schemas/operations.py`, `backend/engines/grammar_builder.py`**:
  - **Adicionados** `SUPPORTED_CHART_TYPES` / `ChartType` com 12 tipos (`bar`, `horizontal_bar`, `grouped_bar`, `stacked_bar`, `line`, `area`, `pie`, `donut`, `scatter`, `histogram`, `box`, `heatmap`) e campos opcionais em `ChartSchema` (`y_axis`, `color_by`, `z_axis`, `orientation`, `barmode`, `x_scale`, `y_scale`).
- **Modificado `backend/engines/chart_mapper.py`**:
  - **Expandido** `map_plan_to_chart_schema()` para todos os 12 tipos com detecção temporal ISO, validação de positividade em `pie`/`donut`, suporte a 1 coluna em `histogram` e 2 dimensões + métrica em `grouped_bar`/`stacked_bar`/`heatmap`; **adicionado** `sort_dataframe_for_chart()` garantindo ordenação cronológica ascendente em `line`/`area`.
- **Modificados `backend/agents/router_agent.py`, `backend/agents/analyst_agent.py`, `backend/agents/designer_agent.py`, `backend/engines/decision_engine.py`**:
  - **Expandido** `_CHART_RE` para rotear `boxplot`, `heatmap`, `donut`/`rosca`, `empilhadas`, `agrupadas`, `área`, `horizontais` para `designer`.
  - **Adicionada** Regra 13 (`CHART SHAPES`) no `_IR_SYSTEM_PROMPT`, ordenação automática de `visual_data` via `sort_dataframe_for_chart()` e guarda Stage B em `_detect_unaggregated_analytical_dump()` para reparar planos de `box`/`histogram` indevidamente agregados; suporte a `y_axis=None` (`histogram`) em `DesignerAgent` e pistas lexicais `region`/`channel` em `DecisionEngine`.
- **Modificado `frontend/components/ChartRenderer.tsx`**:
  - **Adicionada** função pura `buildPlotlySpec(config, data)` implementando os 12 tipos em `react-plotly.js` (`orientation: "h"`, `barmode`, multi-série por `color_by`, `type: "scatter"` + `mode: "lines+markers"` / `fill: "tozeroy"`, `hole: 0.45`, `histogram`, `box`, `heatmap` e `xaxis.type`/`yaxis.type` via `x_scale`/`y_scale`).
- **Adicionados `backend/tests/datasets/chart_benchmark_dataset.csv`, `backend/utils/chart_validators.py`, `backend/tests/test_chart_10_types_suite.py`, `backend/scripts/run_chart_10_types_benchmark.py`**:
  - Dataset determinístico de 120 linhas, validador de tipo/eixos/dtypes/escalas/monotonicidade/soma 100%/oráculos Polars e bateria offline + ao vivo.

### Hipótese Falseável (Self-Harness / AHE) & Evidência Final
- **Hipótese**: Ao expandir o contrato estrito de IR/JSON-Schema/Plotly para 12 tipos de gráfico, ordenar séries temporais deterministicamente no servidor e aplicar guarda Stage B bloqueando agregação em gráficos de distribuição (`box`/`histogram`), o sistema passa a gerar os 10 tipos de gráfico solicitados com tipo, escalas, eixos e valores numéricos exatos frente ao oráculo Polars.
- **Evidência Executada**:
  - `pytest` (12 módulos offline com `THX01_ENABLED=0`, `task-1186`): **73 passed em 28,67s**; `uvx ruff check --select F,E9,B`: **All checks passed (0 erros)**.
  - Frontend (`task-1156`): `npx tsc --noEmit` (**0 erros**) + `npm run build` (**Compiled successfully in 11.1s, exit 0**).
  - Bateria ao vivo `run_chart_10_types_benchmark.py` (`task-1198`, serviços `8089` e `8000` HTTP `200`, `chart_benchmark_dataset.csv` 120 linhas): **10/10 (100,0%) PASS** (`bar`, `horizontal_bar`, `grouped_bar`, `stacked_bar`, `line`, `area`, `pie`, `scatter`, `histogram`, `box`), com SLA `p50=12,02s`, `p95=19,34s`, `max=19,34s`, `0` timeouts.

- **Atualizado `backend/scripts/run_chart_10_types_benchmark.py`** (backup `*.bak_20261205_075803`): adicionada função `render_chart_png()` (Plotly + Kaleido, `1040×560 @2x`, espelhando `ChartRenderer.tsx` com `cliponaxis=False` e `dtick="M1"` para séries `YYYY-MM`), persistência integral de `visual_data` no JSON e gravação automática dos 10 PNGs de auditoria em `backend/benchmark_charts_10_prints/` (re-verificado ao vivo em `task-1222`: `10/10 PASS`, `p50=11,83s`, `max=18,33s`).


---

## [2026-12-06] — Atualização Completa da Documentação & Higiene de `.gitignore`

### Alterações Cirúrgicas (Backups `*.bak_20261206_082126`)
- **Atualizado `.gitignore`**:
  - *Adicionado:* exclusões para backups (`*.bak`, `*.bak_*`, `*.backup_*`), caches de testes/lint (`.ruff_cache/`, `.hypothesis/`, `backend/.hypothesis/`), arquivos WAL/SHM do SQLite (`the_council.db-shm`, `the_council.db-wal`, `backend/the_council.db-shm`, `backend/the_council.db-wal`), artefatos de execução Playwright (`frontend/playwright-report/`, `frontend/test-results/`) e logs/CSV locais (`logs/`, `backend/llama_bench_*.log`, `test_infer.csv`).
  - *Motivo:* evitar versionamento de arquivos transitórios, backups locais e binários de lock SQLite no GitHub.
- **Reescrito `README.md`**:
  - *Removido:* referências obsoletas a Ollama (`gemma-4-E2B`) e links locais `file:///e:/...` que quebravam no GitHub.
  - *Adicionado:* diagrama Mermaid atualizado (6 agentes + `reflection`, `DecisionEngine` THX-01 CPU, `LlamaCppClient`, `PolarsCompiler`, `StatsDossier`, `ChartMapper`, `ArtifactStore`), tabela de benchmarks verificados (IR `24/25`, 8 Eixos `8/8`, 10 Gráficos `10/10`), guia de inicialização com launchers 1-clique (`scripts/launch_the_council.bat`) e links relativos para toda a documentação.
- **Reescrito `ARCHITECTURE.md`**:
  - *Removido:* descrição legada de 4 agentes, `SQLContext` e `PolarsOperation` isolado.
  - *Adicionado:* especificação completa da pilha `llama-server.exe` + `DecisionEngine` (`THX-01` CPU), 6 agentes + nó `reflection`, IR `QueryPlan`/`CompositeQueryPlan` + `StepFilterSpec`, higiene de dados sujos, 12 tipos Plotly, fluxo Mermaid real de `backend/workflow/graph.py`, separação de `AgentState` e contrato da API (`/`, `/health`, `/upload`, `/chat`).
- **Atualizados `docs/code_index.md`, `docs/polars_optimization.md` e `docs/UPDATES_DETAIL.md`**:
  - *Removido:* referências a módulos legados como únicos motores ativos, uso depreciado de `.collect(streaming=True)` e texto corrompido em `UPDATES_DETAIL.md`.
  - *Adicionado:* inventário completo dos módulos reais (`backend/`, `frontend/`, `scripts/`, `docs/`), diretriz `collect(engine="streaming")` com estratégia híbrida `<= 500 MB` / `> 500 MB` e resumo limpo das evoluções arquiteturais até 2026-12.
- **Atualizados `backend/README.md`, `backend/USAGE_GUIDE.md`, `backend/IMPLEMENTATION_STATUS.md` e `frontend/README.md`**:
  - *Removido:* instruções legadas de Ollama/`QueryEngine` antigo e boilerplate `create-next-app` em `frontend/README.md`.
  - *Adicionado:* documentação alinhada ao código atual (`LlamaCppClient`, `PolarsCompiler`, `POST /upload`, `POST /chat`, 12 tipos Plotly, abstenção, `uv run pytest`, `ruff`, Next.js 16 / React 19 / WCAG AA / Playwright).
