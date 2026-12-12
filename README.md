# QueryCompass 🔎
### Natural Language to SQL for Undocumented Databases

[![Open In Colab](https://colab.research.google.com/assets/colab-badge.svg)](https://colab.research.google.com/github/goussasmohamedelhocine-bot/querycompass/blob/main/notebooks/B_Online_Pipeline_and_Evaluation.ipynb)

**QueryCompass** bridges the gap between human questions and complex enterprise databases. It allows users to query databases using plain English, without needing to understand SQL or navigate unfamiliar database schemas.

Powered by Large Language Models (LLMs), semantic schema retrieval, and SQL validation, QueryCompass transforms natural-language questions into executable PostgreSQL queries, retrieves the results through a read-only connection, and presents them through a simple web interface.

---

## ✨ Key Features

- **Natural Language Querying:** Ask questions in plain English instead of writing SQL.
- **Semantic Schema Discovery:** Retrieve relevant database tables using vector embeddings, even when table and column names are cryptic.
- **LLM-Powered SQL Generation:** Generate SQL queries using contextual database schema descriptions.
- **SQL Validation:** Validate generated queries using SQLGlot before execution.
- **Error Recovery:** Retry failed queries with database error feedback.
- **Read-Only Execution:** Execute queries through a restricted PostgreSQL database role.
- **Interactive Web Interface:** Submit questions and view query results through a FastAPI application.

---

## 🏗️ Architecture & Workflow

QueryCompass follows a two-phase architecture. Nothing is trained: both the embedding model and the LLM are used as they are.

### 1. Offline Phase — Schema Understanding & Indexing

Implemented in `A_Offline_Build_Index.ipynb`.

The offline phase prepares the database for natural-language querying.

1. **Database Generation:** Create a synthetic enterprise database containing 68 tables distributed across 6 schemas, with deliberately cryptic table and column names.
2. **Schema Description:** Use an LLM to analyze sample rows and generate meaningful descriptions of database tables.
3. **Embedding Generation:** Convert schema descriptions into vector embeddings.
4. **Semantic Indexing:** Store the embeddings in a PostgreSQL database using pgvector.
5. **Example Bank:** Store solved question and SQL pairs, used for few-shot prompting in variant V4.
6. **Access Control:** Create a dedicated read-only database role for query execution.

### 2. Online Phase — Retrieval, Generation & Execution

Implemented in `B_Online_Pipeline_and_Evaluation.ipynb` and the web application.

When a user submits a question, the system:

1. **Retrieves Relevant Tables:** Searches the vector index to identify the most relevant database tables.
2. **Builds Context:** Provides the LLM with retrieved schema descriptions and relevant database relationships.
3. **Generates SQL:** Produces a PostgreSQL query based on the user's question and retrieved context.
4. **Validates SQL:** Uses SQLGlot to check the generated query against the permitted SQL operations, tables, and columns.
5. **Executes the Query:** Runs the validated query using the read-only database role.
6. **Handles Errors:** If validation or execution fails, or the result is empty, the system can retry query generation using the error feedback.
7. **Returns Results:** Displays the generated SQL and query results to the user.

---

## 🧪 Experimental Evaluation

One of the main objectives of QueryCompass is to evaluate how different schema retrieval and SQL-generation strategies affect query accuracy, efficiency, and reliability.

### Pipeline Variants

Seven pipeline configurations were designed, progressively introducing schema enrichment, semantic retrieval, error recovery, SQL validation, foreign-key expansion, and example-based prompting.

| Variant | Schema Scope | Rich Descriptions | Retries | SQL Validation | FK Expansion | Examples |
|:---|:---|:---:|:---:|:---:|:---:|:---:|
| V0 | All tables | ❌ | 0 | ❌ | ❌ | ❌ |
| V0plus | All tables | ✅ | 0 | ❌ | ❌ | ❌ |
| V1 | Top-K | ✅ | 0 | ❌ | ❌ | ❌ |
| V2 | Top-K | ✅ | 3 | ❌ | ❌ | ❌ |
| V3 | Top-K | ✅ | 3 | ✅ | ❌ | ❌ |
| V3fk | Top-K + parents | ✅ | 3 | ✅ | ✅ | ❌ |
| V4 | Top-K + parents | ✅ | 3 | ✅ | ✅ | ✅ |

### Evaluation Setup

- **Database:** synthetic enterprise database, 68 tables in 6 schemas (including backup and legacy tables).
- **Questions:** 36 questions with verified reference SQL: **8 easy, 14 medium, 14 hard**.
- **Metric:** *execution accuracy*: a query is correct when it returns the same result as the reference query.
- **LLM:** `openai/gpt-oss-120b` via Groq (table descriptions were generated with a Gemini model).
- **Retrieval:** top-K with K = 3.
- **Variants evaluated:** V0, V1, V3 and V4 (limited by free-tier API quotas). V0plus, V2 and V3fk were not run.

### Results

All four evaluated variants were run on the same 36 questions.

| Variant | Correct | Execution Accuracy | Retrieval Recall | Avg. Tables in Prompt | Avg. Prompt Tokens | Avg. LLM Attempts |
|:---:|:---:|:---:|:---:|:---:|:---:|:---:|
| V0 | 31/36 | 86.1% | 100% (all tables) | 68 | 2,308 | 1.00 |
| V1 | 21/36 | 58.3% | 58.3% | 3 | 616 | 1.00 |
| V3 | 23/36 | 63.9% | 58.3% | 3 | 801 | 1.25 |
| **V4** | **35/36** | **97.2%** | **97.2%** | 4.89 | 1,097 | 1.00 |

**Accuracy by difficulty** (correct / total):

| Variant | Easy (8) | Medium (14) | Hard (14) |
|:---:|:---:|:---:|:---:|
| V0 | 6 (75.0%) | 13 (92.9%) | 12 (85.7%) |
| V1 | 8 (100%) | 11 (78.6%) | 2 (14.3%) |
| V3 | 8 (100%) | 11 (78.6%) | 4 (28.6%) |
| **V4** | 8 (100%) | 14 (100%) | 13 (92.9%) |

<p align="center">
  <img src="results/figures/accuracy_by_variant.png" width="48%">
  <img src="results/figures/accuracy_by_difficulty.png" width="48%">
</p>
<p align="center">
  <img src="results/figures/cost.png" width="48%">
  <img src="results/figures/retrieval_recall.png" width="48%">
</p>

<sub>Retrieval recall is the share of questions for which every table needed by the reference query was in the prompt.</sub>

### 🔍 Key Findings

- **Retrieval recall decides the outcome.** Whenever all needed tables were retrieved, the LLM answered correctly in every case (V1: 21/21, V3: 21/21, V4: 35/35). When a needed table was missing, almost every query failed (V1: 0/15, V3: 2/15, V4: 0/1). A model cannot use a table it never sees.
- **V4 is the best configuration:** 35 of 36 questions correct (97.2%) with about **52% fewer prompt tokens** than the all-tables baseline V0 (1,097 vs 2,308). Its only failure was one hard question (Q31) in which retrieval still missed a needed table.
- **Plain top-3 retrieval (V1, V3) hurts hard questions:** hard-question accuracy was 14.3% (V1) and 28.6% (V3), because hard questions need more tables and joins.
- **SQL validation and retries help, but cannot fix a missing table:** from V1 to V3, queries executed without error rose from 88.9% to 97.2% and two more questions were solved (Q29, Q30), at a cost of 1.25 attempts per question.
- **The all-tables baseline V0 is strong (86.1%) at this schema size,** since 68 tables still fit in a prompt. Its errors include two easy questions that depend on status codes (Q1 "active", Q4 "cancelled"), which the plain schema does not explain. Retrieval's main advantage here is a smaller prompt and scalability to larger schemas.

### 🏆 Best Configuration: V4

- **Variant:** V4
- **Top-K:** 3
- **Execution Accuracy:** 97.2% (35 out of 36 questions)
- **LLM:** `openai/gpt-oss-120b` via Groq

V4 combines semantic table retrieval with foreign-key expansion, SQL validation, retry capability, and example-based prompting. It is the configuration used by the web application.

### 🔗 Executed notebook (36 questions)

https://colab.research.google.com/drive/1m5etePcr2eAHYtC7OKpNtFiQ3vi_lj6a?usp=sharing

---

## 🛠️ Technology Stack

| Component | Technology |
|---|---|
| Programming Language | Python |
| Database | PostgreSQL |
| Vector Search | pgvector |
| LLM Inference | Groq API |
| Language Model | OpenAI GPT-OSS 120B |
| SQL Parsing & Validation | SQLGlot |
| LLM Framework | LangChain |
| Backend | FastAPI |
| Frontend | HTML, CSS, JavaScript |
| Development & Evaluation | Jupyter Notebook, Google Colab |

---

## 📁 Repository Structure

```text
querycompass/
├── notebooks/
│   ├── A_Offline_Build_Index.ipynb
│   └── B_Online_Pipeline_and_Evaluation.ipynb
├── webapp/
│   ├── app.py
│   ├── text2sql_engine.py
│   ├── static/index.html
│   ├── requirements.txt
│   ├── .env.example
│   ├── Dockerfile
│   └── docker-compose.yml
├── results/
│   ├── results.csv
│   ├── summary.csv
│   ├── final_config.json
│   └── figures/
├── docs/
│   ├── screenshots/
│   └── text2sql_engine.py
└── README.md
```

---

## 🚀 Getting Started

### Prerequisites

Before running QueryCompass, you will need:

- Python 3.10 or later.
- A PostgreSQL database with the pgvector extension enabled (for example, a Neon database).
- A Groq API key.
- A Google account for running the notebooks in Colab.

### Step 1 — Prepare the Database

1. Create a PostgreSQL database with pgvector support.
2. Obtain your database connection URL.
3. Prepare a password for the dedicated read-only database role.

### Step 2 — Run the Offline Pipeline

Open `A_Offline_Build_Index.ipynb` in Google Colab.

Configure the following Colab Secrets:

- `DB_URL`
- `RO_PASSWORD`
- `GOOGLE_API_KEY` (Gemini, used for the table descriptions)

Run the notebook to:

- Generate the synthetic enterprise database.
- Produce schema descriptions.
- Generate embeddings.
- Build the vector index and the example bank.
- Configure read-only database access.

### Step 3 — Run the Evaluation (Optional)

Open `B_Online_Pipeline_and_Evaluation.ipynb` in Google Colab.

Add `GROQ_API_KEY` to your Colab Secrets, then execute the notebook to evaluate the different pipeline configurations and generate the experimental results. The last step writes `final_config.json`, which contains the best variant.

### Step 4 — Launch the Web Application

Clone the repository and navigate to the web application directory:

```bash
git clone https://github.com/goussasmohamedelhocine-bot/querycompass.git
cd querycompass/webapp
```

Create and activate a virtual environment:

**Windows (PowerShell):**

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
```

**Linux / macOS:**

```bash
python -m venv .venv
source .venv/bin/activate
```

Install dependencies:

```bash
pip install -r requirements.txt
```

Create your environment configuration:

```powershell
copy .env.example .env
```

On Linux/macOS, use:

```bash
cp .env.example .env
```

Edit `.env` and provide the required database credentials and API key. Set `LLM_MODEL=groq:openai/gpt-oss-120b`, `VARIANT=V4` and `K=3`, as in `results/final_config.json`.

### Step 5 — Start QueryCompass

Run the FastAPI application:

```bash
uvicorn app:app --host 127.0.0.1 --port 8000
```

Open your browser and navigate to:

**http://127.0.0.1:8000**

You can now start asking questions about your database in plain English.

---

## 🔐 Security & Safety

QueryCompass incorporates several safeguards to reduce the risks associated with LLM-generated SQL:

- **Read-Only Database Access:** Queries execute using a dedicated database role without write permissions.
- **Single-Statement Enforcement:** The SQL validator restricts execution to a single SQL statement.
- **SELECT-Only Policy:** Only read-oriented SELECT queries are permitted.
- **Schema Validation:** Generated queries are checked against existing tables and columns.
- **Execution Timeout:** Database queries are subject to a 10-second timeout.
- **Unsafe Request Rejection:** Requests involving destructive operations, such as deleting customer records, are refused.

These safeguards provide multiple layers of protection, although they should not be considered a substitute for comprehensive database security.

---

## ⚠️ Limitations & Future Work

- **Synthetic Dataset:** The evaluation uses a synthetic enterprise database, not a real production database, and the 36 questions were written by us.
- **Partial Variant Evaluation:** Only four of the seven designed configurations were tested (V0, V1, V3, V4). Because V3fk was not run, the benefit of foreign-key expansion cannot be separated from the benefit of the few-shot examples; V0plus and V2 were not run either.
- **Example Bank:** The few-shot examples were written for the same synthetic database. They are different from the test questions but follow similar patterns, so V4 may be more favourable than it would be on an unfamiliar database.
- **Sample Size and Repetition:** With 36 questions, one question is worth about 2.8 percentage points, and each question was run once. Small gaps (for example V1 vs V3) should be treated as indications.
- **API Constraints:** Evaluation was limited by free-tier LLM quotas, which is also why timing measurements are not reported.
- **LLM Dependency:** SQL generation quality depends heavily on the selected language model; only `openai/gpt-oss-120b` was evaluated.

### Potential Future Improvements

- Run the remaining variants (V0plus, V2, V3fk) and repeat the runs to measure variability.
- Test additional LLMs and compare their performance.
- Evaluate on larger schemas and on a real benchmark such as BIRD or Spider.
- Improve handling of ambiguous natural-language questions.
- Investigate performance on real-world enterprise databases.

---

## 🔑 Environment Variables & Secrets

API keys, database credentials, and passwords must never be committed to the repository.

Use `webapp/.env.example` as a template and provide your own credentials in `webapp/.env`.

Ensure that `.env` is included in `.gitignore`.

---

## 👨‍💻 Project

**QueryCompass** — A Generative AI project exploring natural-language interfaces for querying undocumented relational databases.

Built as part of the Generative AI coursework, 5th-Year Computer Science Engineering.
