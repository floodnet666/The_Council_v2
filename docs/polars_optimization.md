# Otimização de Performance no Polars (Large Datasets)

Para lidar com arquivos massivos (ex.: `Liquor_Sales.csv` com 4,77 GB e 19.666.763 linhas), o **The Council 2.0** utiliza **Polars `LazyFrame`** (`polars >= 1.36.1`) com execução em streaming, cache por assinatura de arquivo e timeouts calibrados.

---

## 1. Streaming Mode (`engine="streaming"`)

Em Polars `>= 1.36`, o parâmetro `streaming=True` foi depreciado em favor de `engine="streaming"`. No `DataEngine` e no `PolarsCompiler`, todas as materializações potencialmente pesadas utilizam:

```python
# Processa os dados em chunks/batches sem saturar a RAM física
resultado = lazy_df.group_by("coluna").agg(pl.len()).collect(engine="streaming")
```

**Benefícios verificados:**
- Evita estouro de RAM (OOM) e *memory swapping* em tabelas de dezenas de milhões de linhas.
- Permite apurar a contagem exata de linhas e os limites globais `[min_date..max_date]` sem truncar por amostra.

---

## 2. Estratégia Híbrida de Cache e Profiling (`DataEngine`)

O cache global em `backend/engines/data_engine.py` é protegido por `threading.Lock` e indexado pela tupla `(os.path.realpath(path), stat.st_mtime_ns, stat.st_size)`:

- **Arquivos `<= 500 MB`**: materializados em RAM após normalização de cabeçalhos e casting semântico para respostas subsequentes em milissegundos.
- **Arquivos `> 500 MB`**: mantidos em modo `LazyFrame`:
  - O profiling de amostras categóricas lê `10.000` linhas para manter latência inicial baixa.
  - Uma passada streaming global (`pl.len()`, `min()`, `max()` nas colunas `Date`/`Datetime`) garante bounds globais exatos no catálogo (evitando truncamento de datas em janelas relativas como `last_n_months` e `last_n_days`).

---

## 3. Projection & Selection Pushdown

O otimizador do Polars empurra filtros (`.filter()`) e projeções (`.select()`) para o início do plano de leitura. No `PolarsCompiler`, toda a cadeia de filtros, colunas derivadas, agrupamentos canônicos e ordenação é montada integralmente sobre o `LazyFrame` antes de qualquer `.collect(engine="streaming")`.

---

## 4. Poda Semântica de Schema (`< 2 ms`)

Datasets largos (`25+` colunas) degradam a latência de geração estruturada em LLMs locais. O `DecisionEngine.select_relevant_columns()` reduz o catálogo enviado ao LLM para apenas as colunas relevantes à pergunta (com mínimo de 2 métricas numéricas não-ID, inclusão automática de coluna temporal quando há pistas de tempo e tolerância a typos via `difflib`), mantendo o tempo de poda abaixo de `2 ms` em CPU.

---

## 5. Timeouts de Segurança e Resiliência

Em `backend/.env` / `backend/main.py` / `backend/engines/llm_engine.py`:
- **`LLAMA_TIMEOUT_S=90.0`**: limite por chamada ao `llama-server.exe`, com fallback automático para `enable_thinking=False` em caso de `TIMEOUT:` e fail-fast em `CONNECTION_ERROR:`.
- **`REQUEST_TIMEOUT_S=120.0`**: guarda externa via `asyncio.wait_for(..., timeout=REQUEST_TIMEOUT_S)` no endpoint `POST /chat`, evitando requisições presas em concorrência.
