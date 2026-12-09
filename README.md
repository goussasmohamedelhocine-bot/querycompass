# QueryCompass 🔎
### Natural Language to SQL for Undocumented Databases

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

QueryCompass follows a two-phase architecture:

### 1. Offline Phase — Schema Understanding & Indexing

Implemented in `A_Offline_Build_Index.ipynb`.

The offline phase prepares the database for natural-language querying.

1. **Database Generation:** Create a synthetic enterprise database containing 68 tables distributed across 6 schemas, with deliberately cryptic table and column names.
2. **Schema Description:** Use an LLM to analyze sample rows and generate meaningful descriptions of database tables.
3. **Embedding Generation:** Convert schema descriptions into vector embeddings.
4. **Semantic Indexing:** Store the embeddings in a PostgreSQL database using pgvector.
5. **Access Control:** Create a dedicated read-only database role for query execution.

### 2. Online Phase — Retrieval, Generation & Execution

Implemented in `B_Online_Pipeline_and_Evaluation.ipynb` and the web application.

When a user submits a question, the system:

1. **Retrieves Relevant Tables:** Searches the vector index to identify the most relevant database tables.
2. **Builds Context:** Provides the LLM with retrieved schema descriptions and relevant database relationships.
3. **Generates SQL:** Produces a PostgreSQL query based on the user's question and retrieved context.
4. **Validates SQL:** Uses SQLGlot to check the generated query against the permitted SQL operations, tables, and columns.
5. **Executes the Query:** Runs the validated query using the read-only database role.
6. **Handles Errors:** If execution fails, the system can retry query generation using the database error feedback.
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

### Evaluation Results

Due to API usage constraints, four variants (V0, V1, V3, and V4) were evaluated on the same set of 12 questions:

- 4 Easy questions
- 4 Medium questions
- 4 Hard questions

The following results were obtained:

| Variant | Correct Queries | Execution Accuracy | Avg. Tables Retrieved |
|:---:|:---:|:---:|:---:|
| V0 | 10/12 | 83.3% | 68 |
| V1 | 6/12 | 50.0% | 3 |
| V3 | 6/12 | 50.0% | 3 |
| **V4** | **11/12** | **91.7%** | **4.67** |

<sub>Execution accuracy is calculated as the proportion of evaluated questions whose generated SQL produced the expected result.</sub>

### 🏆 Best Configuration: V4

The best-performing configuration was:

- **Variant:** V4
- **Top-K:** 3
- **Execution Accuracy:** 91.7%
- **Correct Queries:** 11 out of 12
- **LLM:** `openai/gpt-oss-120b` via Groq

V4 combines semantic table retrieval with foreign-key relationship expansion, SQL validation, retry capability, and example-based prompting.

It achieved the highest execution accuracy while providing the LLM with substantially less schema context than the baseline, which sends all 68 tables.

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
| Backend | FastAPI |
| Frontend | HTML, CSS, JavaScript |
| Development & Evaluation | Jupyter Notebook, Google Colab |

---

## 📁 Repository Structure

```text
QueryCompass/
│
├── notebooks/
│   ├── A_Offline_Build_Index.ipynb
│   └── B_Online_Pipeline_and_Evaluation.ipynb
│
├── webapp/
│   ├── app.py
│   ├── text2sql_engine.py
│   ├── static/
│   │   └── index.html
│   ├── requirements.txt
│   └── .env.example
│
├── results/
│   ├── results.csv
│   ├── summary.csv
│   ├── final_config.json
│   ├── offline_report.json
│   └── figures/
│
├── docs/
│   ├── design documentation
│   └── screenshots
│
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
- Your LLM API key

Run the notebook to:

- Generate the synthetic enterprise database.
- Produce schema descriptions.
- Generate embeddings.
- Build the vector index.
- Configure read-only database access.

### Step 3 — Run the Evaluation (Optional)

Open `B_Online_Pipeline_and_Evaluation.ipynb` in Google Colab.

Execute the notebook to evaluate the different pipeline configurations and generate the experimental results.

### Step 4 — Launch the Web Application

Clone the repository and navigate to the web application directory:

```bash
cd webapp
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

Edit `.env` and provide the required database credentials and API key.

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

Despite its promising results, QueryCompass has several limitations:

- **Synthetic Dataset:** The current implementation uses a synthetic enterprise database rather than a real-world production database.
- **Limited Evaluation Set:** Only 12 of the 36 available gold-standard questions were evaluated.
- **Partial Variant Evaluation:** Only four of the seven designed configurations were tested.
- **API Constraints:** Evaluation was limited by the Groq free-tier quotas (200K tokens per day and 8K tokens per minute, according to the limits encountered during the experiment).
- **LLM Dependency:** SQL generation quality and execution performance depend heavily on the selected language model.

### Potential Future Improvements

- Expand evaluation to the complete question set.
- Evaluate all seven pipeline configurations.
- Test additional LLMs and compare their performance.
- Introduce larger and more diverse database schemas.
- Improve handling of ambiguous natural-language questions.
- Investigate performance on real-world enterprise databases.

---
### Notebook link for updated question set (36 questions) :

https://colab.research.google.com/drive/1m5etePcr2eAHYtC7OKpNtFiQ3vi_lj6a?usp=sharing
## 🔑 Environment Variables & Secrets

API keys, database credentials, and passwords must never be committed to the repository.

Use `webapp/.env.example` as a template and provide your own credentials in `webapp/.env`.

Ensure that `.env` is included in `.gitignore`.

---

## 👨‍💻 Project

**QueryCompass** — A Generative AI project exploring natural-language interfaces for querying undocumented relational databases.

Built as part of the Generative AI coursework, 5th-Year Computer Science Engineering.

