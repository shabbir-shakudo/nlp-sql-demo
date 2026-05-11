import os
import re
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Dict, List, Tuple

import psycopg2
import psycopg2.extras
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from pydantic import BaseModel

SCHEMA = os.getenv("DATABASE_SCHEMA", "nlp_sql_demo")
ALLOWED_SCHEMA = "nlp_sql_demo"
ALLOWED_PROFILES = {"sales_read", "finance_read"}

app = FastAPI(title="NLP SQL Demo", version="0.1.0")


def db_config() -> Dict[str, Any]:
    return {
        "host": os.getenv("DATABASE_HOST", "supabase-postgresql.hyperplane-supabase.svc.cluster.local"),
        "port": int(os.getenv("DATABASE_PORT", "5432")),
        "dbname": os.getenv("DATABASE_NAME", "postgres"),
        "user": os.getenv("DATABASE_USER", "postgres"),
        "password": os.getenv("DATABASE_PASSWORD", ""),
    }


def get_conn():
    return psycopg2.connect(**db_config())


def jsonify(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return value


def load_context(access_profile: str) -> List[Dict[str, str]]:
    if access_profile not in ALLOWED_PROFILES:
        return []
    with get_conn() as conn, conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute(
            f"""
            SELECT access_profile, doc_type, title, content
            FROM {ALLOWED_SCHEMA}.context_documents
            WHERE access_profile = %s
            ORDER BY context_id
            """,
            (access_profile,),
        )
        return [dict(row) for row in cur.fetchall()]


def schema_context(access_profile: str) -> str:
    common = f"""
Available schema is {ALLOWED_SCHEMA}. Use fully-qualified table names only.
Tables:
- {ALLOWED_SCHEMA}.customers(customer_id, customer_name, segment, region, account_owner, status, created_at)
- {ALLOWED_SCHEMA}.orders(order_id, customer_id, order_date, product_line, amount, status)
""".strip()
    if access_profile == "finance_read":
        common += f"\n- {ALLOWED_SCHEMA}.payments(payment_id, order_id, payment_date, amount, payment_status)"
    return common


def generate_demo_sql(question: str, access_profile: str) -> Tuple[str, str]:
    """Deterministic generator for demo reliability.

    This is where a production app would call Vanna/LLM after retrieving
    access-profile-filtered context. Keeping this deterministic makes the demo
    deployable without external LLM credentials.
    """
    q = question.lower()
    if access_profile == "sales_read":
        if "region" in q and "revenue" in q:
            return (
                "Revenue by region",
                f"""
                SELECT c.region, SUM(o.amount) AS revenue
                FROM {ALLOWED_SCHEMA}.customers c
                JOIN {ALLOWED_SCHEMA}.orders o ON o.customer_id = c.customer_id
                WHERE o.status = 'closed_won'
                GROUP BY c.region
                ORDER BY revenue DESC
                LIMIT 20
                """,
            )
        if "active" in q and "customer" in q:
            return (
                "Active customers",
                f"""
                SELECT customer_name, segment, region, account_owner
                FROM {ALLOWED_SCHEMA}.customers
                WHERE status = 'active'
                ORDER BY customer_name
                LIMIT 50
                """,
            )
        return (
            "Top customers by revenue",
            f"""
            SELECT c.customer_name, c.segment, c.region, SUM(o.amount) AS revenue
            FROM {ALLOWED_SCHEMA}.customers c
            JOIN {ALLOWED_SCHEMA}.orders o ON o.customer_id = c.customer_id
            WHERE o.status = 'closed_won'
            GROUP BY c.customer_name, c.segment, c.region
            ORDER BY revenue DESC
            LIMIT 10
            """,
        )

    if access_profile == "finance_read":
        if "pending" in q or "unpaid" in q:
            return (
                "Pending payments",
                f"""
                SELECT p.payment_id, c.customer_name, p.payment_date, p.amount, p.payment_status
                FROM {ALLOWED_SCHEMA}.payments p
                JOIN {ALLOWED_SCHEMA}.orders o ON o.order_id = p.order_id
                JOIN {ALLOWED_SCHEMA}.customers c ON c.customer_id = o.customer_id
                WHERE p.payment_status <> 'settled'
                ORDER BY p.payment_date DESC
                LIMIT 50
                """,
            )
        return (
            "Collected cash by month",
            f"""
            SELECT date_trunc('month', payment_date)::date AS month, SUM(amount) AS collected_cash
            FROM {ALLOWED_SCHEMA}.payments
            WHERE payment_status = 'settled'
            GROUP BY 1
            ORDER BY 1
            LIMIT 24
            """,
        )

    raise ValueError("Unsupported access profile")


def validate_sql(sql: str, access_profile: str) -> None:
    normalized = re.sub(r"\s+", " ", sql.strip().lower())
    if not normalized.startswith("select"):
        raise ValueError("Only SELECT queries are allowed")
    forbidden = [" insert ", " update ", " delete ", " drop ", " alter ", " truncate ", " create ", ";--"]
    if any(token in f" {normalized} " for token in forbidden):
        raise ValueError("DDL/DML statements are not allowed")
    if " public." in f" {normalized} ":
        raise ValueError("public schema is not allowed")
    allowed_tables = {f"{ALLOWED_SCHEMA}.customers", f"{ALLOWED_SCHEMA}.orders"}
    if access_profile == "finance_read":
        allowed_tables.add(f"{ALLOWED_SCHEMA}.payments")
    referenced = set(re.findall(rf"{ALLOWED_SCHEMA}\.([a-z_]+)", normalized))
    for table in referenced:
        fq = f"{ALLOWED_SCHEMA}.{table}"
        if fq not in allowed_tables:
            raise ValueError(f"Table not allowed for profile {access_profile}: {fq}")


def run_sql(sql: str, access_profile: str) -> List[Dict[str, Any]]:
    validate_sql(sql, access_profile)
    with get_conn() as conn, conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        # Request-local identity bridge. In production this would use Keycloak claims.
        cur.execute("SET LOCAL app.access_profile = %s", (access_profile,))
        cur.execute("SET LOCAL statement_timeout = '5s'")
        cur.execute(sql)
        rows = cur.fetchall()
    return [{k: jsonify(v) for k, v in dict(row).items()} for row in rows]


class AskRequest(BaseModel):
    question: str
    access_profile: str = "sales_read"


@app.get("/")
def root():
    return {
        "app": "NLP SQL Demo",
        "version": "0.1.0",
        "endpoints": {
            "health": "/health",
            "context": "/api/context?access_profile=sales_read",
            "ask": "POST /api/ask",
        },
        "example": "POST /api/ask with JSON body: {\"question\": \"top customers by revenue\", \"access_profile\": \"sales_read\"}",
    }


@app.get("/health")
def health():
    try:
        with get_conn() as conn, conn.cursor() as cur:
            cur.execute("SELECT 1")
            cur.fetchone()
        return {"status": "ok", "schema": ALLOWED_SCHEMA, "profiles": sorted(ALLOWED_PROFILES)}
    except Exception as exc:
        return JSONResponse({"status": "error", "error": str(exc)}, status_code=503)


@app.get("/api/context")
def context(access_profile: str = "sales_read"):
    if access_profile not in ALLOWED_PROFILES:
        return JSONResponse({"error": "unsupported access_profile"}, status_code=403)
    return {
        "access_profile": access_profile,
        "schema_context": schema_context(access_profile),
        "retrieved_context": load_context(access_profile),
    }


@app.post("/api/ask")
def ask(req: AskRequest):
    if req.access_profile not in ALLOWED_PROFILES:
        return JSONResponse({"error": "unsupported access_profile"}, status_code=403)
    title, sql = generate_demo_sql(req.question, req.access_profile)
    rows = run_sql(sql, req.access_profile)
    return {
        "question": req.question,
        "access_profile": req.access_profile,
        "context_summary": schema_context(req.access_profile),
        "retrieved_context": load_context(req.access_profile),
        "answer": title,
        "sql": re.sub(r"\n\s+", "\n", sql.strip()),
        "rows": rows,
        "row_count": len(rows),
    }


if __name__ == "__main__":
    import uvicorn

    port = int(os.getenv("PORT", "8787"))
    uvicorn.run("app:app", host="0.0.0.0", port=port, reload=False)
