# OpoML

OpoML is a backend for competitive exam preparation. Students can ask questions about their study materials and generate reviewed multiple-choice questions with source references. V2 is turning this into a multi-user web application; practice attempts and result review are being rebuilt on the new schema.

The project uses Python, FastAPI, PostgreSQL, pgvector, and the OpenAI API.

## Roadmap

- **V0:** backend, database, automated tests, and performance tracking.
- **V1:** document-based answers and question generation with source references.
- **V2:** web interface and user pilot.
- **V3:** systematic evaluation of retrieval, answers, citations, and generated questions.
- **V4:** ML-based personalization.

## Current features

### V2 foundation (in progress)

- Versioned PostgreSQL schema in `supabase/migrations/` (documents, topics, questions, practices, jobs, per-user daily usage), with row-level security enabled.
- Supabase Auth: the API verifies the access token with the project's public keys (JWKS).
- `GET /me` returns the signed-in user's profile, preferences, and daily usage.

The V0 practice API (questions, attempts) and the question importer were removed in V2. They remain in the git history.

### Study materials and AI

- Extract text from PDFs while retaining page references.
- Split text into overlapping chunks and generate embeddings.
- Store documents, chunks, and embeddings in PostgreSQL.
- Answer questions using semantic retrieval and source citations.
- Generate question batches and review them with a separate model call.
- Generate sets of up to 100 questions through the CLI, subject to available content and a batch limit.

Question generation and review run through the CLI. Saving generated questions through the API is being rebuilt for V2.

## Limitations

- The API verifies Supabase Auth tokens and offers the library (folders and PDF documents). Tests can be generated and read; answering, scoring, history, and the web interface are not built yet. The command-line scripts in "Study materials" below (`import_document`, `ask_document`, the generation scripts) were written for the V1 schema and no longer match the V2 database.
- PDF ingestion currently uses command-line scripts. OCR and reliable extraction from complex layouts are not implemented.
- Document queries use semantic search. Hybrid search and conversation history are not implemented.
- Generated content can contain mistakes. Automated review checks questions and options against the sources but does not currently review explanations.
- A generation request may return fewer questions than requested. Rejected questions are not automatically repaired.
- Multi-batch generation runs sequentially. Progress is printed in the terminal; background jobs and automatic resume are not implemented.
- Duplicate detection within a generated set compares normalized statements. It does not detect paraphrases.
- Repeating a generation request can incur additional API charges and produce another batch.

Source citations identify the material used to generate an answer. They do not establish that the material is accurate or up to date.

## Local setup

The commands below target Ubuntu or WSL and require Python 3.12.

From the repository root:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

### Application configuration

Copy the template:

```bash
cp .env.example .env
```

Configure your Supabase PostgreSQL Session pooler connection and OpenAI credentials:

```dotenv
DB_HOST=your-session-pooler-host
DB_PORT=5432
DB_NAME=postgres
DB_USER=your-database-user
DB_PASSWORD='your-database-password'

SUPABASE_URL=https://your-project-ref.supabase.co
SUPABASE_SERVICE_ROLE_KEY=your-service-role-key

OPENAI_API_KEY=your-openai-api-key
OPENAI_EMBEDDING_MODEL=text-embedding-3-small
OPENAI_GENERATION_MODEL=your-generation-model
OPENAI_REVIEW_MODEL=your-review-model
```

Use the database password configured for the Supabase project, not your Supabase account password.

`SUPABASE_URL` is the project URL. The API uses it to fetch the public keys that verify access tokens (`<SUPABASE_URL>/auth/v1/.well-known/jwks.json`) and to check the token issuer. It is not a secret.

`SUPABASE_SERVICE_ROLE_KEY` **is** a secret: it can read and write every file in Storage and bypasses row-level security. The backend uses it only to store, download, sign, and delete the uploaded PDFs. Keep it in `.env`; it must never reach the frontend, a log, or a chat.

Before uploading documents, create a **private** Storage bucket named `documents` in the Supabase dashboard (Storage → New bucket, leave "Public bucket" off).

`OPENAI_REVIEW_MODEL` is optional. If omitted, the reviewer uses `OPENAI_GENERATION_MODEL`.

Optionally set `OPENAI_PRICE_GENERATION_INPUT`, `..._GENERATION_OUTPUT`, `..._REVIEW_INPUT`, `..._REVIEW_OUTPUT`, and `..._EMBEDDING_INPUT` (USD per million tokens) to record an estimated cost for each generation job. A missing price counts as 0. Cached-input discounts are ignored, so the figure leans high.

Choose models compatible with the structured-output and reasoning settings used by the scripts. The current database schema stores embeddings with 1536 dimensions.

AI operations incur OpenAI API usage charges.

Do not commit `.env`, `.env.test`, or files under `data/`. Configuration templates must contain placeholders only.

### Application database

The schema is defined by timestamped migrations in `supabase/migrations/`, applied in filename order. Never edit a migration that has already been applied; add a new one.

Each migration is tested first against the local `opoml_test` database (see below) and only then applied to Supabase, for example with the Supabase CLI (`supabase link`, then `supabase db push`).

**Warning:** the first migration, `20261117000000_drop_v1_schema.sql`, drops the V1 tables. Do not apply it to a database whose V0/V1 data you want to keep.

## Run the API

With the virtual environment active:

```bash
python -m uvicorn app.main:app --reload
```

- API: http://127.0.0.1:8000/
- Interactive documentation: http://127.0.0.1:8000/docs

### Endpoints

| Method | Path | Description |
|---|---|---|
| GET | `/` | Return service information. |
| GET | `/me` | Return the signed-in user's profile, preferences, and today's usage. |
| GET | `/topics` | List the user's folders (flat list with `parent_id`). |
| POST | `/topics` | Create a folder `{name, parent_id}`. |
| PATCH | `/topics/{id}` | Rename and/or move a folder (`parent_id: null` moves it to the root). |
| DELETE | `/topics/{id}` | Delete a folder and its subfolders. Documents are kept. |
| POST | `/documents` | Upload a PDF (multipart field `file`). Returns `202`; processing runs in the background. |
| GET | `/documents`, `/documents/{id}` | List documents / read one, with `status` (`processing`, `ready`, `failed`). |
| PATCH | `/documents/{id}` | Rename a document. |
| DELETE | `/documents/{id}` | Delete a document (see below). |
| GET | `/documents/{id}/file` | A temporary (5 minutes) signed URL of the original PDF. |
| GET | `/topics/{id}/documents?recursive=` | Documents of a folder, optionally including its subfolders. |
| PUT, DELETE | `/topics/{id}/documents/{document_id}` | Link / unlink a document to a folder. |
| POST | `/practices/estimate` | For `{"document_ids": [...], "topic_ids": [...]}`: the most questions possible now, available chunks, today's remaining limit, documents skipped because they are not ready, and `few_chunks` (under 15 chunks: the test may come out incomplete). |
| POST | `/practices` | Create a test: `{"document_ids": [...], "topic_ids": [...], "question_count": 1-100, "option_count": 3-5, "time_limit_seconds": 1-10800 or null, "penalty_mode": "none" or "standard"}`. Returns `202`; generation runs in the background. |
| GET | `/practices?status=&limit=&offset=` | The user's tests, newest first, with their results. |
| GET | `/practices/{id}` | State, progress, deadline and server time; the questions without the solution. |
| POST | `/practices/{id}/start` | Start a ready test; the clock starts here. |
| PUT | `/practices/{id}/questions/{question_id}/answer` | Save `{"option_id": n}`, or remove it with `null`. |
| PATCH | `/practices/{id}/questions/{question_id}` | Flag as doubtful `{"is_flagged": true}`. |
| POST | `/practices/{id}/submit` | Grade the test and return the result. |
| GET | `/practices/{id}/review` | Answers, solution, explanation and source; `409` until submitted. |

Every route except `/` requires `Authorization: Bearer <Supabase access token>`. A resource of another user answers `404`. Responses: `401` without a valid token (the same generic message for every cause), `503` if the Supabase keys cannot be fetched.

- **Folders:** names are 1–100 characters, unique among siblings (`409`), at most 5 levels deep (`422`); moving a folder into itself or its descendants is `422`.
- **Upload:** only PDFs (`422`), up to 50 MB (`413`); the same file twice for the same user is `409`. The file is processed into 700-token chunks (70 shared) with embeddings. A scanned PDF without text, or an encrypted or corrupt one, ends as `failed` with a message; delete it to upload again. The `file` upload size is checked after the body is received, so a reverse proxy should also cap request bodies in production.
- **Delete:** the PDF, chunks and embeddings are removed, and so are questions that never appeared in a test. Questions that did appear stay, deactivated and without embedding, together with the user's tests and statistics.
- **Selection:** documents by id (must be ready, `409`) and/or folders with their subfolders (documents not ready are skipped). A test takes at most one question per chunk, so asking for more than the content allows is `422` with `max_questions`.
- **Daily limit:** 100 questions per day (Europe/Madrid). They are reserved atomically when the test is created (`429` with `remaining`) and settled when generation ends: only the questions actually stored count, and they are never refunded.
- **Question generation:** up to four chunks at a time, drawn uniformly at random. Each yields two candidates with five options; code checks their structure (no crossed answers such as "all of the above") and their statements (no references to the source text, no law that the chunk does not name), a second model solves them without seeing the marked answer, and the best accepted one that is not a duplicate is stored. The file name is never sent to the models. Chunks that yield nothing are replaced; once no untried chunk is left, those whose candidates were all rejected get one more try (at most three times the chunks needed, second tries included). The test shows 3, 4, or 5 options: the correct one plus the most plausible distractors.
- **Partial and failed tests:** with at least one question the test is `ready`, even if fewer than requested; with none it is `failed`. OpenAI errors are retried by the background job, which only generates what is missing.
- **Duplicates:** an identical statement in the same document is always discarded. Similarity by embeddings exists but is off until its threshold is calibrated (`DUPLICATE_SIMILARITY_THRESHOLD` in `app/generation.py`).
- **Time limit of a new test:** leaving `time_limit_seconds` out and sending `null` are different. Left out, the test takes the user's preferred time from the profile (which may be no limit). `null` means no limit for this test, whatever the profile says. `penalty_mode` left out (or `null`) takes the profile's.
- **Taking a test:** with a time limit the questions are hidden until the test starts. Answers are only accepted while it is in progress and before the deadline (`409` otherwise). A test past its deadline counts as submitted by timeout, at the deadline; it is graded by the first write on it, its review, or the watchdog (reads write nothing). Submitting twice returns the same result.
- **Score:** out of 10 over the questions the test really has, never negative. With the standard penalty each error takes away 1/(options − 1) of a right answer; blanks do not subtract.
- **Background jobs:** uploads and tests create a row in `jobs`. A watchdog (at startup and every minute) re-runs jobs that stopped or never started, up to 3 attempts, and also retries file deletions that failed.

`GET /me` creates the profile on the first authenticated request. The daily day is the calendar day in Europe/Madrid.

The V0 endpoints (`/questions`, `/attempts`, `/topics/validate`, `/topics/{id}/performance`, `/documents/{id}/ask`, `/documents/{id}/generate-questions`) were removed and now return `404`.

## Manual checks against the real services

These scripts read everything from `.env` and never print its values. Besides the variables above they need `SUPABASE_ANON_KEY`, `CHECK_USER_EMAIL`, and `CHECK_USER_PASSWORD` (a test user created in Supabase Auth).

| Command | Checks |
|---|---|
| `bash scripts/check_me.sh` | A real access token against `GET /me`. |
| `python scripts/check_storage.py` | Upload, download, signed URL, privacy, and deletion in Storage. |
| `python scripts/check_generation.py [file.pdf] [--questions N] [--keep]` | PDF upload and test generation with the real OpenAI API (costs money; the text is sent to OpenAI). Prints each chunk, its discarded candidates, and its best question. |
| `python scripts/list_similar_questions.py` | The most similar question pairs of the test user, to calibrate the duplicate threshold. |

## Import a study document

Place a text-based PDF in `data/documents/`. The example below uses `study_material.pdf`; replace it with your filename.

Run each step separately:

```bash
python -m app.extract_document "data/documents/study_material.pdf"
python -m app.chunk_document "data/extracted/study_material.json"
python -m app.embed_document "data/chunks/study_material.json"
python -m app.import_document \
  "data/documents/study_material.pdf" \
  "data/embeddings/study_material.json"
```

Inspect the extracted text before generating embeddings. A successful extraction does not guarantee correct reading order or complete text.

The import command prints the document identifier used by subsequent commands and API requests. Embedding generation calls OpenAI; importing saved embeddings does not.

## Ask a document

Replace `1` with an imported document identifier:

```bash
python -m app.ask_document 1 \
  --query "¿Qué derechos reconoce el documento a las víctimas?"
```

The result includes the answer, cited sources, page references, and token usage.

## Generate and import questions

### Generate a reviewed batch

```bash
python -m app.generate_reviewed_questions 1 \
  --question-count 3 \
  --option-count 3
```

The command saves the context, generated batch, review, and final result under a separate directory in `data/generation_runs/`.

### Generate a larger set

```bash
python -m app.generate_question_set 1 \
  --question-count 6 \
  --option-count 3 \
  --max-batches 3
```

Each generation call requests at most five questions. Accepted questions accumulate until the requested count is reached or the available contexts or batch budget are exhausted.

Without `--max-batches`, the limit is `ceil(question_count / 5) + 2`.

Results are saved under `data/question_sets/`. A `partial` result means the requested count was not reached within the available budget and contexts. It can still contain usable questions.

These commands generate and review questions but do not save them to the database. The V0 importer was removed; saving generated questions will return with the V2 document pipeline.

## Tests

### Tests without external service calls

```bash
python -m pytest tests/ --ignore=tests/integration/ -v
```

These tests use simulated database and AI responses. They check validation, endpoint behavior, and multi-batch coordination without calling OpenAI or connecting to Supabase.

Application database configuration in `.env` is still required because the application engine is constructed during import.

### Local integration database

Integration tests use a separate PostgreSQL database named `opoml_test` on `127.0.0.1`.

For PostgreSQL 16 on Ubuntu or WSL:

```bash
sudo apt update
sudo apt install postgresql-16 postgresql-16-pgvector
pg_lsclusters
```

The cluster must be running. If using another PostgreSQL major version, install its matching pgvector package.

Open the administration console:

```bash
sudo -u postgres psql
```

Create the role and database once:

```sql
CREATE ROLE opoml_test_user LOGIN;
\password opoml_test_user
CREATE DATABASE opoml_test OWNER opoml_test_user;
\q
```

Enable pgvector in the test database:

```bash
sudo -u postgres psql -p 5432 -d opoml_test -v ON_ERROR_STOP=1 -c "
CREATE SCHEMA IF NOT EXISTS extensions AUTHORIZATION opoml_test_user;
CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA extensions;
GRANT USAGE ON SCHEMA extensions TO opoml_test_user;
"
```

No schema needs to be loaded by hand. At the start of the integration run, the test fixture drops and recreates the `public` schema of `opoml_test`, creates a minimal `auth.users` stand-in, and applies every file in `supabase/migrations/` in order. The role `opoml_test_user` must own the `public` schema, and PostgreSQL 15 or later with pgvector 0.5 or later is required.

Copy the test configuration template:

```bash
cp .env.test.example .env.test
```

Set the local credentials:

```dotenv
TEST_DB_HOST=127.0.0.1
TEST_DB_PORT=5432
TEST_DB_NAME=opoml_test
TEST_DB_USER=opoml_test_user
TEST_DB_PASSWORD='your-local-test-password'
```

Integration tests also require the application configuration in `.env`. Database access is redirected to the local test engine.

Run them with:

```bash
python -m pytest tests/integration/ -v
```

They apply the migrations and execute real SQL: the V2 integrity constraints (composite foreign keys, `CHECK`s, partial unique indexes, cascades) and `GET /me`. Each test runs inside a transaction that is rolled back afterwards.

### Complete test suite

With both configuration files prepared and local PostgreSQL running:

```bash
python -m pytest tests/ -v
```

Uvicorn does not need to be running. Endpoint tests use FastAPI's `TestClient`.

Passing tests verify the covered software behavior; they do not establish the factual quality of generated content.