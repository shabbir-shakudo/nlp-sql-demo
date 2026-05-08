# NLP SQL Demo

A minimal production-pattern NLP-to-SQL demo for Supabase/Postgres.

This app demonstrates the shape of a Vanna-style production pattern:

- Context/training is treated as retrievable context, not model fine-tuning.
- Data lives in a non-public schema: `nlp_sql_demo`.
- Requests include an access profile such as `sales_read` or `finance_read`.
- Context retrieval is filtered by access profile.
- SQL execution is read-only and table/schema allowlisted.
- A simple deterministic SQL generator is included so the demo works even without an LLM key.

## Endpoints

- `GET /health`
- `GET /api/context?access_profile=sales_read`
- `POST /api/ask`

Example:

```bash
curl -X POST http://localhost:8787/api/ask \
  -H 'Content-Type: application/json' \
  -d '{"question":"top customers by revenue", "access_profile":"sales_read"}'
```

## Environment

```env
DATABASE_HOST=supabase-postgresql.hyperplane-supabase.svc.cluster.local
DATABASE_PORT=5432
DATABASE_NAME=postgres
DATABASE_USER=postgres
DATABASE_PASSWORD=...
DATABASE_SCHEMA=nlp_sql_demo
PORT=8787
```

## Demo questions

Sales profile:

- top customers by revenue
- revenue by region
- active customers

Finance profile:

- collected cash by month
- unpaid or pending payments
```
