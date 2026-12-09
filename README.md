# OpoML

OpoML is an application for competitive exam preparation. Students upload their study documents and take multiple-choice tests generated and reviewed by AI, with source references. It is a multi-user web application: a FastAPI backend (this folder) and a web interface (`frontend/`).

The backend uses Python, FastAPI, PostgreSQL, pgvector, Supabase (Auth and Storage), and the OpenAI API. The web interface uses React, Vite, TypeScript, and Tailwind.

## Roadmap

- **V0:** backend, database, automated tests, and performance tracking.
- **V1:** document-based answers and question generation with source references.
- **V2:** multi-user web application: login, library, test generation, solving, result, and review.
- **V3:** pilot with real users, reporting of questions, and systematic evaluation of retrieval, answers, citations, and generated questions.
- **V4:** ML-based personalization.

## Current features

### Foundation

- Versioned PostgreSQL schema in `supabase/migrations/` (documents, topics, questions, practices, jobs, per-user daily usage), with row-level security enabled.
- Supabase Auth: the API verifies the access token with the project's public keys (JWKS).
- `GET /me` returns the signed-in user's profile, preferences, and daily usage.

The V0 practice API (questions, attempts), the question importer, and the V1 command-line tools (ingestion, document questions with retrieval, batch generation) were removed in V2. They remain in the git history.

### Study materials and tests

- Upload PDFs; text is extracted keeping page references, split into overlapping chunks, and embedded.
- Organize documents in folders.
- Generate tests of up to 100 questions, reviewed by a second model, with a daily limit.
- Take them with an optional time limit and penalty, then review answers, explanations, and sources.
- Delete a test that has not been started.
- The web interface in `frontend/` covers all of the above: login, library, folders, generating a test, solving it one question at a time, its result, and its review with filters.

## Limitations

- Nothing is deployed and there is no deployment guide yet: the project runs locally.
- Not built yet: immediate correction, custom penalty, reporting a question, reusing or repeating questions, completing a partial test, a list view of the solving screen, a full paginated history, and a statistics endpoint (statistics are already recorded).
- Only text-based PDFs: there is no OCR, and complex layouts may be extracted in the wrong order.
- Generated content can contain mistakes. The automated review checks questions and options against their source, not the explanations, and its judgment varies between runs.
- A test may get fewer questions than requested, especially from short documents.
- Only identical statements are treated as duplicates; paraphrases are not detected yet.
- Background work runs inside the API process, not in a persistent queue: jobs interrupted by a restart resume when the API runs again, which can incur additional OpenAI charges.

Source citations identify the material used to generate an answer. They do not establish that the material is accurate or up to date.

## License

Released under the [MIT License](LICENSE).

## Local setup

The commands below target Ubuntu or WSL and require Python 3.12 (backend) and Node 26 (web interface, for example with nvm). You also need a Supabase project and an OpenAI API key.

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

`FRONTEND_ORIGINS` lists the browser origins allowed to call the API (comma-separated, for example `http://localhost:5173`). Empty means none; `*` is ignored.

`OPENAI_REVIEW_MODEL` is optional. If omitted, the reviewer uses `OPENAI_GENERATION_MODEL`.

Optionally set `OPENAI_PRICE_GENERATION_INPUT`, `..._GENERATION_OUTPUT`, `..._REVIEW_INPUT`, `..._REVIEW_OUTPUT`, and `..._EMBEDDING_INPUT` (USD per million tokens) to record an estimated cost for each generation job. A missing price counts as 0. Cached-input discounts are ignored, so the figure leans high.

Choose models compatible with the structured-output and reasoning settings used by the scripts. The current database schema stores embeddings with 1536 dimensions.

AI operations incur OpenAI API usage charges.

Do not commit `.env`, `.env.test`, or files under `data/`. Configuration templates must contain placeholders only.

### Application database

The schema is defined by timestamped migrations in `supabase/migrations/`, applied in filename order. Never edit a migration that has already been applied; add a new one.

Each migration is tested first against the local `opoml_test` database (see below) and only then applied to Supabase.

Apply them by pasting each file, in filename order, into the Supabase SQL Editor (dashboard → SQL Editor → New query → Run). The migrations of this project were applied that way, so the Supabase CLI has no migration history: **do not run `supabase db push`**, because it would try to apply all of them again, including the one that drops tables.

**Warning:** the first migration, `20261117000000_drop_v1_schema.sql`, drops the V1 tables. Do not apply it to a database whose V0/V1 data you want to keep.

### Users

Users are managed by Supabase Auth. Public sign-up is meant to be off: in the Supabase dashboard, under Authentication, turn off new sign-ups and create each account by hand (Users → Add user, with email and password). The first authenticated `GET /me` creates the user's profile.

## Run the API

With the virtual environment active:

```bash
python -m uvicorn app.main:app --reload
```

- API: http://127.0.0.1:8000/
- Interactive documentation: http://127.0.0.1:8000/docs

## Run the web interface

The web interface needs the API running and `FRONTEND_ORIGINS=http://localhost:5173` in the API's `.env`. In another terminal:

```bash
cd frontend
cp .env.example .env.local
npm install
npm run dev      # http://localhost:5173
```

Fill in `frontend/.env.local`: `VITE_SUPABASE_URL` (the project URL), `VITE_SUPABASE_ANON_KEY` (the public "anon" or "publishable" key), and `VITE_API_URL` (where the API runs, `http://127.0.0.1:8000` above). Everything in that file ends up in the browser: never put the `service_role` key or any other secret in it (the web reports a secret key as a configuration error, and `npm run build` fails, naming the variable, if any `VITE_*` value is an `sb_secret_` key or a `service_role` token; other kinds of secrets are not detected). Sign in with an account created in Supabase (see "Users").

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
| DELETE | `/practices/{id}` | Delete a test that has not been started (`ready` or `failed`; `409` otherwise). Returns `204`. |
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
- **Deleting a test:** only a `ready` or `failed` test can be deleted. It gives nothing back to the daily limit (its reservation was already closed, and the questions that were generated keep counting). The generated questions stay in the database; only the test's own rows go, and the cost of its generation job is kept. A test that has a report cannot be deleted (`409`). Repeating the request answers `404`.
- **Duplicates:** an identical statement in the same document is always discarded. Similarity by embeddings exists but is off until its threshold is calibrated (`DUPLICATE_SIMILARITY_THRESHOLD` in `app/generation.py`).
- **Time limit of a new test:** leaving `time_limit_seconds` out and sending `null` are different. Left out, the test takes the user's preferred time from the profile (which may be no limit). `null` means no limit for this test, whatever the profile says. `penalty_mode` left out (or `null`) takes the profile's.
- **Taking a test:** with a time limit the questions are hidden until the test starts. Answers are only accepted while it is in progress and before the deadline (`409` otherwise). A test past its deadline counts as submitted by timeout, at the deadline; it is graded by the first write on it, its review, or the watchdog (reads write nothing). Submitting twice returns the same result.
- **Score:** out of 10 over the questions the test really has, never negative. With the standard penalty each error takes away 1/(options − 1) of a right answer; blanks do not subtract.
- **Background jobs:** uploads and tests create a row in `jobs`. A watchdog (at startup and every minute) re-runs jobs that stopped or never started, up to 3 attempts, and also retries file deletions that failed.

`GET /me` creates the profile on the first authenticated request. The daily day is the calendar day in Europe/Madrid.

The V0 endpoints (`/questions`, `/attempts`, `/topics/validate`, `/topics/{id}/performance`, `/documents/{id}/ask`, `/documents/{id}/generate-questions`) were removed and now return `404`.

## Run with Docker

For running and testing locally, **not for deployment**. It needs Docker with Compose v2 and `buildx`. Every port is published on `127.0.0.1` only. All commands run from the project root.

### API and web interface

With `.env` and `frontend/.env.local` filled in as described above:

```bash
docker compose --env-file frontend/.env.local --profile app up --build
```

- Web interface: http://localhost:8080 (use `localhost`, not `127.0.0.1`: the API only allows that origin).
- API: http://127.0.0.1:8000/
- The API reads `.env` when the container starts; the images hold no secrets. Compose removes quotes, but **cuts a value at an unquoted `$`**: write such values in single quotes.
- The API container receives **the whole `.env`**, including values it does not use, such as the `CHECK_USER_*` credentials of the manual checks. That is acceptable for local testing only: **do not run a deployment this way**; give it only the variables it needs, from the platform's secret store.
- The `VITE_*` values are written into the JavaScript at build time, so changing them needs `--build`. They are public: never put a secret key there. The build refuses a Supabase secret key, but the value may remain in Docker's build cache: rotate it and run `docker builder prune`.
- `docker compose config` prints the values of `.env`: do not paste its output anywhere.

Stop it with `Ctrl+C`, then `docker compose --profile app down`.

### Test database

A throwaway PostgreSQL with pgvector on port `5433`, as an alternative to the local installation under "Local integration database". With `.env.test` filled in and `TEST_DB_PORT=5433`:

```bash
docker compose --env-file .env.test --profile test up -d --wait db
python -m pytest tests/integration/ -v
docker compose --profile test down
```

The data lives in memory and is lost when the container stops. The password is set when the container is created.

The application itself cannot use this database: it requires TLS (`sslmode=require`) and the container has none.

### Smoke test

```bash
bash scripts/smoke_docker.sh
```

It builds and starts everything with the fake values of `docker/smoke.env`, checks the images, the HTTP responses and the test database, and removes it all. No real service is called. It needs ports `5433`, `8000` and `8080` free.

### Limits

- `.dockerignore` is an allowlist: only `requirements.txt` and `app/*.py` reach the API image. A subpackage of `app/` or a file that is not `.py` must be added to it, or it is silently left out. `frontend/.dockerignore` works the same way.
- `tiktoken` downloads its tokenizer from the internet the first time a document is processed and keeps it in the temporary directory. Every new container downloads it again, and without internet access processing fails.

## Manual checks against the real services

These scripts read everything from `.env` and never print its values. Besides the variables above they need `SUPABASE_ANON_KEY`, `CHECK_USER_EMAIL`, and `CHECK_USER_PASSWORD` (a test user created in Supabase Auth).

| Command | Checks |
|---|---|
| `bash scripts/check_me.sh` | A real access token against `GET /me`. |
| `python scripts/check_storage.py` | Upload, download, signed URL, privacy, and deletion in Storage. |
| `python scripts/check_generation.py [file.pdf] [--questions N] [--keep]` | PDF upload and test generation with the real OpenAI API (costs money; the text is sent to OpenAI). Prints each chunk, its discarded candidates, and its best question. |
| `python scripts/check_attempt.py [--practice N] [--expire]` | Taking a test that is already generated, end to end (start, answer, submit, review, timer with `--expire`). Costs nothing at OpenAI, but it submits that test for good and changes the test account's statistics. |
| `python scripts/list_similar_questions.py` | The most similar question pairs of the test user, to calibrate the duplicate threshold. |

## Tests

### Tests without external service calls

```bash
python -m pytest tests/ --ignore=tests/integration/ -v
```

These tests use simulated database and AI responses. They check validation and endpoint behavior without calling OpenAI or connecting to Supabase.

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

### Web interface tests

```bash
cd frontend
npm test         # vitest, no API or Supabase needed
npm run lint
npm run build    # type-checks and builds
```

Passing tests verify the covered software behavior; they do not establish the factual quality of generated content.