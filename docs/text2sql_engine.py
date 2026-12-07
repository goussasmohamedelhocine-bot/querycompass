"""
text2sql_engine.py  --  GENERATED from the project notebooks (common setup + retrieval + pipeline cells).
Do not edit by hand: change the notebooks and regenerate, or copy the changes back.

Phase 2 (online) of the Text-to-SQL system:
    question -> schema retrieval (pgvector) -> LLM -> SQLGlot validation -> read-only execution -> self-correction.
It requires that the offline phase (notebook A) has been run: the database, the read-only role,
t2s_meta.schema_index and (optionally) t2s_meta.example_bank must exist.
"""


import os, re, json, time, hashlib
import numpy as np
import pandas as pd
import sqlglot
from sqlglot import exp
from sqlglot.optimizer.qualify import qualify
from sqlglot.errors import ParseError, OptimizeError
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

try:
    from dotenv import load_dotenv
    load_dotenv()                                     # reads a .env file (same file as the web app) if there is one
except ImportError:
    pass

# ---- Colab only: load API keys from Colab Secrets (uncomment) ----
# from google.colab import userdata
# os.environ["GOOGLE_API_KEY"] = userdata.get("GOOGLE_API_KEY")

# ---- Database ----
DB_URL = os.getenv("DB_URL", "postgresql+psycopg2://postgres:postgres@localhost:5432/postgres")
# Accept the connection string exactly as Neon / Supabase show it (we add the driver name, and drop quotes or a leading "psql ")
DB_URL = DB_URL.strip()
if DB_URL.startswith("psql "):
    DB_URL = DB_URL[5:].strip()
DB_URL = DB_URL.strip("'\"")
for _prefix in ("postgresql://", "postgres://"):
    if DB_URL.startswith(_prefix):
        DB_URL = "postgresql+psycopg2://" + DB_URL[len(_prefix):]
RO_PASSWORD = os.getenv("RO_PASSWORD", "")
RO_URL = os.getenv("RO_URL") or make_url(DB_URL).set(username="ro_agent", password=RO_PASSWORD).render_as_string(hide_password=False)
DIALECT = "postgres"                                  # SQL flavour for SQLGlot

# Which PostgreSQL schemas does the system answer questions about?
#   - default: the six schemas of our demo enterprise database (built in notebook A)
#   - your own database: set INDEX_SCHEMAS="public" (or "sales,hr,...") or INDEX_SCHEMAS="auto" to use every user schema
INDEX_SCHEMAS = os.getenv("INDEX_SCHEMAS", "sales,hr,inv,fin,archive,legacy")
INDEX_TABLE   = "t2s_meta.schema_index"               # our own metadata schema (never visible to the agent)
EXAMPLE_TABLE = "t2s_meta.example_bank"               # few-shot examples (question + SQL pairs)
ROW_CAP = int(os.getenv("ROW_CAP", "0")) or None      # max rows returned to a user (None = no cap; the web app sets 500)

# ---- LLM ----
LLM_MODEL = os.getenv("LLM_MODEL", "google_genai:gemini-3.5-flash")   # CHECK the current model name in the provider docs
LLM_SLEEP = float(os.getenv("LLM_SLEEP", "0"))        # seconds to wait after each NEW call (use 4 to 6 on free tiers)
CACHE_FILE = "llm_cache.json"                         # every answer is cached here: re-running costs nothing

engine = create_engine(DB_URL, pool_pre_ping=True, pool_recycle=300)       # admin connection
ro_engine = create_engine(RO_URL, pool_pre_ping=True, pool_recycle=300)    # read-only connection (the agent uses this one)

def discover_schemas(eng):
    """All user schemas of the database (everything except system schemas and our own metadata schema)."""
    q = text("""SELECT schema_name FROM information_schema.schemata
                WHERE schema_name NOT IN ('information_schema', 't2s_meta') AND schema_name NOT LIKE 'pg\\_%' ORDER BY 1""")
    with eng.connect() as conn:
        return [r[0] for r in conn.execute(q)]

ALL_SCHEMAS = discover_schemas(engine) if INDEX_SCHEMAS.strip() == "auto" else [s.strip() for s in INDEX_SCHEMAS.split(",") if s.strip()]
print("Schemas in scope:", ALL_SCHEMAS)
print("Config ready | LLM:", LLM_MODEL)


def clean(msg, n=300):
    """Strip terminal colour codes from SQLGlot messages and shorten them."""
    return re.sub(r"\x1b\[[0-9;]*m", "", str(msg))[:n]


# Node types that must never appear in a query coming from the LLM
FORBIDDEN = tuple(
    getattr(exp, name) for name in
    ["Insert", "Update", "Delete", "Drop", "Create", "Alter", "Command", "TruncateTable", "Merge", "Grant"]
    if hasattr(exp, name)   # hasattr: some node names differ between SQLGlot versions, so we skip missing ones
)

# Root node types we accept: SELECT, UNION / INTERSECT / EXCEPT (called SetOperation in newer SQLGlot versions), subquery
ALLOWED_ROOTS = (exp.Select, exp.Subquery, exp.Union, getattr(exp, "SetOperation", exp.Union))

def validate_sql(sql, schema, allowed_tables=None, dialect=DIALECT):
    """Check an LLM-generated query WITHOUT running it.

    sql             : the query string
    schema          : {schema: {table: {column: type}}} dictionary
    allowed_tables  : optional set of 'schema.table' names the query may use (None = any table in `schema`)
    returns         : (ok: bool, message: str)
    """
    # 1) Syntax: parse into a tree (parse() returns a list: one entry per statement)
    try:
        statements = sqlglot.parse(sql, dialect=dialect)
    except ParseError as e:
        return False, f"Syntax error: {clean(e)}"
    statements = [s for s in statements if s is not None]
    if len(statements) != 1:
        return False, "Exactly one SQL statement is allowed."
    tree = statements[0]

    # 2) Read-only guard
    if tree.find(*FORBIDDEN) is not None:
        return False, "Only read-only SELECT queries are allowed."
    if not isinstance(tree, ALLOWED_ROOTS):
        return False, f"Only SELECT queries are allowed (got {type(tree).__name__})."

    # 3) Table allow-list (ignore names that are just CTEs defined inside the query)
    cte_names = {c.alias for c in tree.find_all(exp.CTE)}
    known = {f"{s}.{t}" for s, tables in schema.items() for t in tables}
    allowed = set(allowed_tables) if allowed_tables is not None else known
    for t in tree.find_all(exp.Table):
        if t.name in cte_names and not t.db:
            continue
        full = f"{t.db}.{t.name}" if t.db else t.name
        if full not in known:
            return False, f"Unknown table '{full}'. Known tables: {sorted(known)}"
        if full not in allowed:
            return False, f"Table '{full}' is not in the allowed set for this question: {sorted(allowed)}"

    # 4) Columns: resolve every column against the schema
    try:
        qualify(tree.copy(), schema=schema, dialect=dialect)
    except OptimizeError as e:
        return False, f"Column problem: {clean(e)}"

    return True, "OK"


def get_schema_dict(eng, schemas=ALL_SCHEMAS):
    """Return {schema: {table: {column: data_type}}} read from information_schema."""
    query = text("""
        SELECT table_schema, table_name, column_name, data_type
        FROM information_schema.columns
        WHERE table_schema = ANY(:schemas)
        ORDER BY table_schema, table_name, ordinal_position
    """)
    schema = {}
    with eng.connect() as conn:
        for s, t, c, dtype in conn.execute(query, {"schemas": list(schemas)}):
            schema.setdefault(s, {}).setdefault(t, {})[c] = dtype
    return schema

def to_pgvector(vec):
    """numpy vector -> text like '[0.01,0.02,...]' understood by pgvector."""
    return "[" + ",".join(f"{x:.6f}" for x in vec) + "]"


try:
    from langchain.chat_models import init_chat_model
    llm = init_chat_model(LLM_MODEL, temperature=0)       # LangChain picks the provider class from the prefix. If your provider rejects temperature, remove that argument
except Exception as e:
    llm = None
    print("LLM not available yet:", clean(e, 200))
    print("-> install the provider package and set the API key (see Setup A / B), then re-run this cell.")

def _to_text(content):
    """Some providers return a list of content blocks instead of a string."""
    if isinstance(content, str):
        return content
    return "".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in content)

LLM_CACHE = json.load(open(CACHE_FILE)) if os.path.exists(CACHE_FILE) else {}

def call_llm(prompt, use_cache=True):
    """Send a prompt to the LLM and return the text answer."""
    if llm is None:
        raise NotImplementedError("No LLM configured: see Setup A/B/D")
    key = hashlib.sha256((LLM_MODEL + "||" + prompt).encode()).hexdigest()
    if use_cache and key in LLM_CACHE:
        return LLM_CACHE[key]
    for attempt in range(4):
        try:
            out = _to_text(llm.invoke(prompt).content).strip()
            break
        except Exception as e:
            wait = 15 * (attempt + 1)
            print(f"LLM error ({clean(e, 80)}); waiting {wait}s then retrying")
            time.sleep(wait)
    else:
        raise RuntimeError("LLM failed 4 times in a row")
    LLM_CACHE[key] = out
    json.dump(LLM_CACHE, open(CACHE_FILE, "w"))
    time.sleep(LLM_SLEEP)
    return out


from sentence_transformers import SentenceTransformer
embedder = SentenceTransformer("all-MiniLM-L6-v2")     # 384-dim vectors, free, CPU
print("Embedding model ready")


def retrieve_tables(question, k=5, exclude_schemas=()):
    """Top-k tables for a question, from the pgvector index. Returns [('schema.table', similarity), ...]."""
    qvec = embedder.encode(question, normalize_embeddings=True)
    sql = text(f"""
        SELECT schema_name, table_name, 1 - (embedding <=> CAST(:q AS vector)) AS similarity
        FROM {INDEX_TABLE}
        WHERE schema_name <> ALL(CAST(:excl AS text[]))      -- optional: leave some schemas out (e.g. 'archive')
        ORDER BY embedding <=> CAST(:q AS vector)            -- closest first
        LIMIT :k
    """)
    with engine.connect() as conn:
        rows = conn.execute(sql, {"q": to_pgvector(qvec), "k": k, "excl": list(exclude_schemas)}).fetchall()
    return [(f"{s}.{t}", round(float(sim), 3)) for s, t, sim in rows]

def get_fk_pairs(eng, schemas=ALL_SCHEMAS):
    """All foreign keys as (child_table, parent_table) pairs, e.g. ('sales.tbl_ord_line', 'sales.tbl_ord_hdr')."""
    q = text("""
        SELECT cn.nspname || '.' || c.relname, pn.nspname || '.' || p.relname
        FROM pg_constraint con
        JOIN pg_class c      ON c.oid = con.conrelid
        JOIN pg_namespace cn ON cn.oid = c.relnamespace
        JOIN pg_class p      ON p.oid = con.confrelid
        JOIN pg_namespace pn ON pn.oid = p.relnamespace
        WHERE con.contype = 'f' AND cn.nspname = ANY(:schemas)
    """)
    with eng.connect() as conn:
        return [(a, b) for a, b in conn.execute(q, {"schemas": list(schemas)})]

def expand_with_parents(tables, fk_pairs, max_extra=3):
    """Foreign-key expansion (our stretch improvement): add the tables that the retrieved tables point to,
    so that join paths (e.g. order line -> order header -> customer) are not broken by a missed bridge table."""
    result = list(tables)
    extra = 0
    for child, parent in fk_pairs:
        if child in tables and parent not in result and extra < max_extra:
            result.append(parent)
            extra += 1
    return result

def retrieve_examples(question, k=3, exclude_question=None):
    """Few-shot examples: the k most similar SOLVED questions (question + SQL) from the example bank.
    Returns [] if the bank does not exist. 'exclude_question' prevents an evaluation question from retrieving itself."""
    qvec = embedder.encode(question, normalize_embeddings=True)
    sql = text(f"""
        SELECT question, sql_text FROM {EXAMPLE_TABLE}
        WHERE question <> :excl
        ORDER BY embedding <=> CAST(:q AS vector)
        LIMIT :k
    """)
    try:
        with engine.connect() as conn:
            return [(a, b) for a, b in conn.execute(sql, {"q": to_pgvector(qvec), "k": k, "excl": exclude_question or ""})]
    except Exception:
        return []


def sample_rows(eng, schema, table, n=3):
    """n sample rows as a list of dicts (all values turned into text, NULL shown as 'NULL')."""
    with eng.connect() as conn:
        df = pd.read_sql(text(f'SELECT * FROM "{schema}"."{table}" LIMIT {n}'), conn)
    return df.astype(object).where(df.notna(), "NULL").astype(str).to_dict(orient="records")

def value_hints(eng, schema, table, columns, max_distinct=8):
    """For text columns with few distinct values, list the values (e.g. {'ord_stat_cd': ['CANC','PAID','SHIP']})."""
    hints = {}
    with eng.connect() as conn:
        for col, dtype in columns.items():
            if dtype in ("character varying", "character", "text"):
                vals = [r[0] for r in conn.execute(text(f'SELECT DISTINCT "{col}" FROM "{schema}"."{table}" WHERE "{col}" IS NOT NULL LIMIT {max_distinct + 1}'))]
                if 0 < len(vals) <= max_distinct:
                    hints[col] = sorted(vals)
    return hints


# Everything the pipeline needs to know about the database, loaded once.
SCHEMA = get_schema_dict(ro_engine)                                  # {schema: {table: {column: type}}}
ALL_TABLES = [f"{s}.{t}" for s, tabs in SCHEMA.items() for t in tabs]
FK_PAIRS = get_fk_pairs(engine)                                      # table-level foreign keys (for expansion)

# Column-level primary and foreign keys, so the prompt can show how to JOIN
_keys_sql = text("""
    SELECT n.nspname || '.' || c.relname AS tbl, a.attname AS col, con.contype AS kind,
           fn.nspname || '.' || fc.relname || '.' || fa.attname AS ref
    FROM pg_constraint con
    JOIN pg_class c      ON c.oid = con.conrelid
    JOIN pg_namespace n  ON n.oid = c.relnamespace
    CROSS JOIN LATERAL unnest(con.conkey, COALESCE(con.confkey, ARRAY[]::smallint[])) AS u(attnum, fattnum)
    JOIN pg_attribute a  ON a.attrelid = c.oid AND a.attnum = u.attnum
    LEFT JOIN pg_class fc      ON fc.oid = con.confrelid
    LEFT JOIN pg_namespace fn  ON fn.oid = fc.relnamespace
    LEFT JOIN pg_attribute fa  ON fa.attrelid = fc.oid AND fa.attnum = u.fattnum
    WHERE con.contype IN ('p', 'f') AND n.nspname = ANY(:schemas)
""")
PK, FK = {}, {}
with engine.connect() as conn:
    for tbl, col, kind, ref in conn.execute(_keys_sql, {"schemas": ALL_SCHEMAS}):
        if kind == "p":
            PK.setdefault(tbl, set()).add(col)
        else:
            FK.setdefault(tbl, {})[col] = ref

# Descriptions written in notebook 02 (stored in the index table)
with engine.connect() as conn:
    DESC = {f"{s}.{t}": d for s, t, d in conn.execute(text(f"SELECT schema_name, table_name, description FROM {INDEX_TABLE}"))}

print(len(ALL_TABLES), "tables |", len(FK_PAIRS), "foreign keys |", len(DESC), "descriptions")


# Sample rows and value hints are fetched lazily (only for tables that end up in a prompt) and cached.
_SAMPLE_CACHE, _HINT_CACHE = {}, {}

def get_samples(tbl, n=2):
    if tbl not in _SAMPLE_CACHE:
        s, t = tbl.split(".")
        _SAMPLE_CACHE[tbl] = sample_rows(ro_engine, s, t, n)
    return _SAMPLE_CACHE[tbl]

def get_hints(tbl):
    if tbl not in _HINT_CACHE:
        s, t = tbl.split(".")
        _HINT_CACHE[tbl] = value_hints(ro_engine, s, t, SCHEMA[s][t])
    return _HINT_CACHE[tbl]


def format_table(tbl, rich=True):
    """Describe one table for the prompt.
    rich=False -> only names, types and keys (what a 'plain DDL' baseline sees)
    rich=True  -> plus description, allowed code values and two example rows (what our retrieval stage provides)"""
    s, t = tbl.split(".")
    lines = []
    head = f"TABLE {tbl}"
    if rich:
        head += f"  -- {DESC.get(tbl, '')}"
    lines.append(head)
    hints = get_hints(tbl) if rich else {}
    for col, dtype in SCHEMA[s][t].items():
        tag = ""
        if col in PK.get(tbl, ()):          tag += " PK"
        if col in FK.get(tbl, {}):          tag += f" FK->{FK[tbl][col]}"
        if col in hints:                    tag += f"  [values: {', '.join(hints[col])}]"
        lines.append(f"  {col} {dtype}{tag}")
    if rich:
        samples = get_samples(tbl)
        for row in samples:
            lines.append("  example row: " + ", ".join(f"{k}={v}" for k, v in row.items()))
    return "\n".join(lines)

def build_context(tables, rich=True):
    """Schema text for a list of 'schema.table' names."""
    return "\n\n".join(format_table(t, rich) for t in tables)

def est_tokens(s):
    return len(s) // 4              # rough rule: 1 token ~ 4 characters


SQL_PROMPT = """You are an expert PostgreSQL data analyst.
Write ONE read-only SQL query that answers the question, using ONLY the tables and columns listed below.

Rules:
- Always qualify table names with their schema (for example schema_name.table_name).
- Return only the columns needed to answer the question, in the order they are asked.
- Use PostgreSQL syntax. Never use INSERT, UPDATE, DELETE or any DDL.
- Output only the SQL query inside a ```sql code block, with no explanation.

DATABASE SCHEMA:
{context}
{examples}
QUESTION: {question}
{feedback}"""

EXAMPLES_BLOCK = """
SIMILAR QUESTIONS ALREADY SOLVED (use them as patterns for style and SQL structure; the schema above is authoritative):
{items}
"""

FEEDBACK_BLOCK = """
YOUR PREVIOUS ATTEMPT:
```sql
{prev_sql}
```
IT FAILED WITH THIS MESSAGE:
{error}
Write a corrected query. Fix the problem described above."""

def extract_sql(text_out):
    """Take the SQL from an LLM answer (inside a ```sql fence if present)."""
    m = re.search(r"```(?:sql)?\s*(.*?)```", text_out, flags=re.S | re.I)
    sql = (m.group(1) if m else text_out).strip()
    return sql.rstrip(";").strip()

def generate_sql(question, context, prev_sql=None, error=None, examples=None):
    """Ask the LLM for a query. If prev_sql/error are given, include them as feedback (self-correction).
    If examples [(question, sql), ...] are given, show them as few-shot patterns."""
    feedback = FEEDBACK_BLOCK.format(prev_sql=prev_sql, error=error) if error else ""
    ex = EXAMPLES_BLOCK.format(items="\n".join(f"Q: {q}\nSQL: {s}" for q, s in examples)) if examples else ""
    prompt = SQL_PROMPT.format(context=context, question=question, feedback=feedback, examples=ex)
    return extract_sql(call_llm(prompt)), prompt


def execute_sql(sql, timeout_ms=10000, eng=None, max_rows=None):
    """Run a query with the READ-ONLY connection and a time limit. Returns a DataFrame or raises.
    max_rows: stop reading after this many rows (protects the web app from huge results)."""
    with (eng or ro_engine).connect() as conn:
        with conn.begin():
            conn.execute(text(f"SET LOCAL statement_timeout = {int(timeout_ms)}"))    # kill queries longer than 10 s
            if max_rows:
                res = conn.execute(text(sql))
                return pd.DataFrame(res.fetchmany(max_rows), columns=list(res.keys()))
            return pd.read_sql(text(sql), conn)

def clean_db_error(e):
    """Short, useful version of a database error (what we send back to the LLM)."""
    msg = str(getattr(e, "orig", e)).strip().splitlines()
    return " ".join(l.strip() for l in msg[:3])[:400]


VARIANTS = {
    "V0":     dict(retrieval=False, rich=False, retries=0, validate=False, fk=False, fewshot=False),
    "V0plus": dict(retrieval=False, rich=True,  retries=0, validate=False, fk=False, fewshot=False),
    "V1":     dict(retrieval=True,  rich=True,  retries=0, validate=False, fk=False, fewshot=False),
    "V2":     dict(retrieval=True,  rich=True,  retries=3, validate=False, fk=False, fewshot=False),
    "V3":     dict(retrieval=True,  rich=True,  retries=3, validate=True,  fk=False, fewshot=False),
    "V3fk":   dict(retrieval=True,  rich=True,  retries=3, validate=True,  fk=True,  fewshot=False),
    "V4":     dict(retrieval=True,  rich=True,  retries=3, validate=True,  fk=True,  fewshot=True),
}

def answer_question(question, variant="V3", k=5, exclude_schemas=()):
    """The whole pipeline for one question. Returns a dict with the SQL, the result, and measurements."""
    cfg, t0 = VARIANTS[variant], time.time()

    # 1) which tables does the LLM get to see?
    if cfg["retrieval"]:
        tables = [n for n, _ in retrieve_tables(question, k, exclude_schemas)]
        if cfg["fk"]:
            tables = expand_with_parents(tables, FK_PAIRS)
    else:
        tables = ALL_TABLES
    context = build_context(tables, rich=cfg["rich"])
    examples = retrieve_examples(question, 3, exclude_question=question) if cfg["fewshot"] else None

    # 2) generate -> (validate) -> execute -> feedback loop
    sql, error, df = None, None, None
    best_sql, best_df = None, None                    # last query that executed successfully (even if empty)
    attempts, prompt_chars, blocked, log = 0, 0, 0, []
    for attempt in range(cfg["retries"] + 1):
        sql, prompt = generate_sql(question, context, prev_sql=sql, error=error, examples=examples)
        attempts += 1
        prompt_chars += len(prompt)
        error = None

        if cfg["validate"]:                                           # SQLGlot: check BEFORE touching the database
            ok, msg = validate_sql(sql, SCHEMA)
            if not ok:
                error = msg
                blocked += msg.startswith("Only")
                log.append(("validator", msg))
                continue
        try:
            df = execute_sql(sql, max_rows=ROW_CAP)
        except Exception as e:                                        # runtime error from PostgreSQL
            error = clean_db_error(e)
            log.append(("database", error))
            continue
        best_sql, best_df = sql, df
        if cfg["validate"] and df.empty and attempt < cfg["retries"]:  # suspicious: valid query but nothing returned
            error = ("The query ran but returned 0 rows. Re-check the filters, code values (see [values: ...] "
                     "in the schema), join conditions and the tables used.")
            log.append(("empty", error))
            continue
        error = None
        break

    success = error is None or best_df is not None
    return {"variant": variant, "question": question,
            "sql": best_sql if best_sql else sql, "df": best_df, "ok": success and best_df is not None,
            "error": None if success else error, "attempts": attempts, "tables": tables,
            "prompt_tokens": prompt_chars // 4, "seconds": round(time.time() - t0, 2),
            "blocked_unsafe": blocked, "log": log}




# =====================================================================================
# Web-app API layer (not part of the notebooks): configuration from environment + JSON-safe answers
# =====================================================================================
import datetime as _dt
from decimal import Decimal as _Dec

DEFAULT_VARIANT = os.getenv("VARIANT", "V3")                    # chosen in notebook B (Part 17)
DEFAULT_K = int(os.getenv("K", "5"))
DEFAULT_EXCLUDE = tuple(s.strip() for s in os.getenv("EXCLUDE_SCHEMAS", "").split(",") if s.strip())
MAX_QUESTION_CHARS = 500
ROW_CAP = ROW_CAP or 500                                        # never return more than this many rows to a user
QUERY_LOG = os.getenv("QUERY_LOG", "queries.log")               # audit log: every question and the SQL that was run

def _jsonable(v):
    if v is None or isinstance(v, (bool, int, str)):
        return v
    if isinstance(v, (float, np.floating)):
        return None if np.isnan(v) else float(v)
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, _Dec):
        return float(v)
    if isinstance(v, (_dt.date, _dt.datetime, pd.Timestamp)):
        return str(v)
    return str(v)

def ask(question, variant=None):
    """Answer one question. Returns a JSON-serialisable dict: sql, columns, rows, tables, attempts, seconds, error..."""
    question = (question or "").strip()
    if not question:
        raise ValueError("The question is empty.")
    if len(question) > MAX_QUESTION_CHARS:
        raise ValueError(f"The question is too long (max {MAX_QUESTION_CHARS} characters).")
    variant = variant or DEFAULT_VARIANT
    if variant not in VARIANTS:
        raise ValueError(f"Unknown variant '{variant}'. Choose one of {list(VARIANTS)}.")
    r = answer_question(question, variant, k=DEFAULT_K, exclude_schemas=DEFAULT_EXCLUDE)
    df = r["df"]
    out = {"question": question, "variant": variant, "ok": bool(r["ok"]), "sql": r["sql"], "error": r["error"],
           "tables": r["tables"], "attempts": r["attempts"], "seconds": r["seconds"], "prompt_tokens": r["prompt_tokens"],
           "blocked_unsafe": r["blocked_unsafe"], "columns": [], "rows": [], "row_count": 0, "truncated": False,
           "corrections": [{"source": s, "message": m} for s, m in r["log"]]}
    if df is not None:
        out["columns"] = [str(c) for c in df.columns]
        out["row_count"] = int(len(df))
        out["truncated"] = len(df) >= ROW_CAP
        out["rows"] = [[_jsonable(v) for v in row] for row in df.head(ROW_CAP).itertuples(index=False, name=None)]
    try:
        with open(QUERY_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps({"t": _dt.datetime.now().isoformat(timespec="seconds"), "q": question, "variant": variant,
                                "sql": out["sql"], "ok": out["ok"], "attempts": out["attempts"], "error": out["error"]}) + "\n")
    except Exception:
        pass
    return out

def health():
    """Status of every component the app depends on."""
    status = {"llm_configured": llm is not None, "llm_model": LLM_MODEL, "tables": len(ALL_TABLES), "schemas": ALL_SCHEMAS,
              "variant": DEFAULT_VARIANT, "index_rows": len(DESC)}
    try:
        with engine.connect() as conn:
            status["example_bank_rows"] = conn.execute(text(f"SELECT COUNT(*) FROM {EXAMPLE_TABLE}")).scalar()
    except Exception:
        status["example_bank_rows"] = 0
    return status
