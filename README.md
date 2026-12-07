# QueryCompass

Plain-language questions for undocumented databases. QueryCompass turns a natural-language question into a safe PostgreSQL query, runs it on a read-only connection and shows the result.

## How it works

1. **Offline phase (notebook A).** Builds a synthetic enterprise database (68 tables, 6 schemas, cryptic names). An LLM describes each table from sample rows, and the descriptions are embedded in a pgvector index. A read-only database role is created.
2. **Online phase (notebook B and the web app).** For each question: retrieve the most relevant tables from the index, ask the LLM for SQL, validate it with SQLGlot, run it on the read-only role, and retry on errors.

## Pipeline variants

| Variant | Tables sent | Schema text | Retries | Validator | FK expansion | Examples |
|---|---|---|---|---|---|---|
| V0 | all | plain | 0 | no | no | no |
| V0plus | all | rich | 0 | no | no | no |
| V1 | top-k | rich | 0 | no | no | no |
| V2 | top-k | rich | 3 | no | no | no |
| V3 | top-k | rich | 3 | yes | no | no |
| V3fk | top-k + parents | rich | 3 | yes | yes | no |
| V4 | top-k + parents | rich | 3 | yes | yes | yes |

## Results

[FILL: paste the table from summary.csv here, and the best variant from final_config.json]

Evaluated on 12 questions (4 easy, 4 medium, 4 hard) with variants V0, V1, V3 and V4 and k = 3.

## Repository structure

```
notebooks/   A_Offline_Build_Index.ipynb, B_Online_Pipeline_and_Evaluation.ipynb
webapp/      FastAPI app (app.py, text2sql_engine.py, static/index.html)
results/     results.csv, summary.csv, final_config.json, offline_report.json, figures/
docs/        design document and screenshots
```

## How to run

1. Create a free PostgreSQL database with pgvector (for example on Neon) and a free Groq API key.
2. Run notebook A in Google Colab. Add Colab Secrets: `DB_URL`, `RO_PASSWORD` and your LLM key.
3. Run notebook B in Colab to evaluate the variants (optional).
4. Run the web app:
   ```
   cd webapp
   python -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   copy .env.example .env     (then fill in your values)
   uvicorn app:app --host 127.0.0.1 --port 8000
   ```
5. Open http://127.0.0.1:8000

## Safety

- SQLGlot validator: one statement only, SELECT only, tables and columns must exist.
- The queries run on a read-only database role with a 10-second timeout.
- Requests such as "delete all customers" are refused.

## Limitations

- The database is synthetic and the question set is small: 12 of the 36 gold questions were evaluated, because the free Groq tier allows only 200K tokens per day and 8K per minute.
- Only 4 of the 7 variants were evaluated for the same reason.
- Results depend strongly on the LLM used (openai/gpt-oss-120b on Groq).

## Secrets

No keys or passwords are stored in this repository. Copy `webapp/.env.example` to `.env` and fill in your own values.