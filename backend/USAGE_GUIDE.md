# Guia de Uso — The Council 2.0 Backend

Este guia descreve como interagir com a API HTTP e os motores determinísticos do **The Council 2.0** (`PolarsCompiler`, `QueryPlan` / `CompositeQueryPlan`, `DataEngine`, `ChartMapper` e `AnalystAgent`).

---

## 1. Fluxo HTTP Principal

### Upload de Dataset (`POST /upload`)
Aceita arquivos `.csv` e `.parquet` (extensão validada e nome sanitizado):
```bash
curl -X POST http://127.0.0.1:8000/upload \
  -F "file=@vendas.csv"
```
Retorna o caminho salvo (`file_path`) para uso em `/chat`.

### Consulta Analítica / Visual / RAG (`POST /chat`)
```bash
curl -X POST http://127.0.0.1:8000/chat \
  -H "Content-Type: application/json" \
  -d '{
    "message": "Top 5 produtos por receita nos últimos 6 meses em gráfico de barras horizontais",
    "session_id": "sessao-01",
    "file_path": "uploads/vendas.csv"
  }'
```

**Estrutura da Resposta:**
```json
{
  "response": "Texto analítico fluido no idioma da pergunta (sem vazamento de JSON).",
  "visual_data": [{"product": "...", "total_revenue": 12345.67}],
  "visual_config": {
    "chart_type": "horizontal_bar",
    "x_axis": "product",
    "y_axis": "total_revenue",
    "orientation": "h",
    "x_scale": "linear",
    "y_scale": "category",
    "title": "..."
  },
  "status": "success"
}
```

### Saúde do Serviço (`GET /health`)
Verifica disponibilidade do FastAPI e conectividade com `llama-server.exe`.

---

## 2. Tipos de Consulta Suportados

### Análises Simples (`QueryPlan`)
- **Agregações & KPIs**: `"Qual o total de receita e a média de unidades vendidas?"`
- **Agrupamentos & Top-N**: `"Top 3 produtos no último semestre por quantidade de vendas"` (usa `last_n_months` sobre bounds globais do dataset)
- **Correlação de Pearson**: `"Qual a correlação entre preço unitário e unidades vendidas?"` (`op="corr"`, com `spurious_risk` no `StatsDossier`)
- **Higiene de Dados Sujos**: sentinelas (`N/A`, `NULL`, `-`, `#N/A`), células vazias (`is_not_null`), formatos mistos de data e consolidação automática de caixa/acentos (`'Des Moines'` + `'DES MOINES'`).

### Consultas Compostas e Dependentes (`CompositeQueryPlan`)
- **Comparação de rankings**: `"Os top 5 produtos mais vendidos correspondem aos top 5 com maior valor de vendas? Qual a melhor cidade?"`
- **Subqueries dependentes (`step_filters`)**: `"Para os top 3 produtos em volume, qual o faturamento mensal de cada um?"`

### Abstenção Estruturada (`unanswerable_reason`)
Quando a pergunta exige colunas inexistentes ou não deriváveis (ex.: imposto ICMS ausente no schema), o sistema se abstém explicitamente no idioma do usuário em vez de alucinar métricas.

### 12 Tipos de Gráficos Plotly
Basta solicitar o formato desejado na pergunta (em PT, EN, IT, ES, FR ou DE):
- `bar`, `horizontal_bar`, `grouped_bar`, `stacked_bar`
- `line`, `area` (ordenação cronológica ascendente automática)
- `pie`, `donut`
- `scatter`, `histogram`, `box` (guarda Stage B preserva linhas brutas para quartis/distribuição), `heatmap`

### Relatórios Executivos & RAG
- **Relatórios (`ReportingAgent`)**: `"Gere um relatório executivo das análises feitas nesta sessão"` (consome o `ArtifactStore`).
- **Documentação Técnica (`LibrarianAgent`)**: `"Como fazer rolling mean no Polars?"` (busca vetorial FAISS).

---

## 3. Uso Programático Direto (`DataEngine` + `PolarsCompiler`)

```python
from engines.data_engine import DataEngine
from engines.polars_compiler import PolarsCompiler
from schemas.query_plan import AggregationSpec, FilterSpec, QueryPlan, SortSpec

data_engine = DataEngine()
data_engine.load_data("tests/datasets/chart_benchmark_dataset.csv")

plan = QueryPlan(
    group_by=["region"],
    aggregations=[AggregationSpec(column="revenue", op="sum", alias="total_revenue")],
    filters=[FilterSpec(column="date", op="last_n_months", value=6)],
    sort_by=[SortSpec(column="total_revenue", descending=True)],
    limit=5,
    chart_override="horizontal_bar",
)

compiler = PolarsCompiler()
result_df, meta = compiler.execute(data_engine.df, plan)
print(result_df)
```

---

## 4. Troubleshooting

| Sintoma | Causa Provável | Solução |
| :--- | :--- | :--- |
| `CONNECTION_ERROR:` no chat | `llama-server.exe` não está ouvindo na porta `8089` | Execute `scripts\start_llama_council.ps1` ou `scripts\launch_the_council.bat`. |
| HTTP `400` ao informar `file_path` | Caminho fora das raízes permitidas (`_allowed_data_roots`) | Use `POST /upload` ou caminhos dentro de `uploads/`, `data/` ou `backend/tests/datasets/`. |
| Timeout em pergunta composta | Tempo acima de `LLAMA_TIMEOUT_S` / `REQUEST_TIMEOUT_S` | O `AnalystAgent` aplica fallback automático para `enable_thinking=False`; ajuste `REQUEST_TIMEOUT_S` em `backend/.env` se necessário. |
| Testes offline lentos no carregamento | `THX-01` inicializando em CPU durante `pytest` | Defina `THX01_ENABLED=0` ao executar a suíte offline. |
