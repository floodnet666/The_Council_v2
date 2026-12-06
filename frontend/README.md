# The Council 2.0 — Frontend

Interface web interativa em **Next.js 16**, **React 19**, **Tailwind CSS 4** e **Plotly.js 3.3**, desenhada sob a estética *Enterprise Minimalist Dark* com conformidade **WCAG AA** (ver [`PRODUCT.md`](../PRODUCT.md)).

---

## Stack & Componentes

- **Framework**: Next.js `16.0.8` (App Router) + React `19.2.1` + TypeScript `5`.
- **Visualização**: `plotly.js` `3.3.0` + `react-plotly.js` `2.6.0` (`components/ChartRenderer.tsx` com `buildPlotlySpec` cobrindo 12 tipos: `bar`, `horizontal_bar`, `grouped_bar`, `stacked_bar`, `line`, `area`, `pie`, `donut`, `scatter`, `histogram`, `box`, `heatmap`).
- **Componentes Principais**:
  - `app/page.tsx` — layout responsivo com gestão de sessões e drawer móvel (`< md`).
  - `app/globals.css` — tokens do tema escuro e variáveis tipográficas (`Geist`).
  - `components/ChatInterface.tsx` — chat analítico com upload CSV/Parquet, atributos ARIA e alvos de toque `>= 44×44px`.
  - `components/DataTable.tsx` — tabela paginada com proteção para resultados escalares/unitários.
  - `components/ChartRenderer.tsx` — renderização determinística Plotly a partir de `visual_config` + `visual_data`.
- **Observabilidade**: `@opentelemetry/api`, `@vercel/otel`, `@sentry/nextjs`.

---

## Comandos

```bash
cd frontend
npm install

# Desenvolvimento (http://localhost:3000)
npm run dev

# Checagem de tipos e build de produção
npx tsc --noEmit
npm run build

# Lint
npm run lint

# Testes E2E e acessibilidade (Playwright)
npx playwright test
```
