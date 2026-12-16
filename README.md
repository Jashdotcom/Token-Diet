# Token-Diet

Token-Diet is a Django application for retrieving relevant document passages, removing low-value and redundant context, and comparing the resulting LLM usage and latency with a normal RAG baseline.

The project is an evaluation prototype, not a claim that compression always improves answer quality or latency. Dashboard numbers are sourced from stored documents, benchmark runs, and LLM usage metadata. Answer quality remains `N/A` until a result is manually reviewed.

## Problem and approach

Long retrieved contexts can use unnecessary prompt tokens. Token-Diet applies question-to-chunk relevance scoring and semantic redundancy removal before generation. The Normal RAG baseline sends its retrieved chunks without this compression step.

```mermaid
flowchart LR
    U[Question] --> R[Semantic retrieval]
    D[PDF / DOCX / TXT] --> X[Extract, chunk, embed]
    X --> DB[(SQLite documents and embeddings)]
    DB --> R
    R --> N[Normal RAG prompt]
    R --> S[Cross-Encoder relevance scoring]
    S --> F[Low-relevance filtering]
    F --> C[Redundancy removal]
    C --> T[Token-Diet prompt]
    N --> L[OpenAI-compatible LLM]
    T --> L
    L --> A[Answer, usage, timings]
    A --> H[(Query history / benchmark results)]
```

## Architecture and technology

- Django 6 application with Django REST Framework endpoints.
- SQLite at `db.sqlite3` for debug/local use, or a PostgreSQL database configured by `DATABASE_URL` for deployment.
- PDF, DOCX, and TXT extraction; word-based chunking with overlap.
- `all-MiniLM-L6-v2` embeddings, cosine similarity retrieval, and `cross-encoder/ms-marco-MiniLM-L6-v2` relevance ranking.
- OpenAI-compatible chat completions using the existing `LLM_API_KEY`, `LLM_BASE_URL`, and `LLM_MODEL` configuration.
- Django-rendered responsive dashboard; no separate frontend build system.

Embedding and Cross-Encoder models are loaded lazily and cached for the process. Redundancy filtering reuses embeddings stored on chunks when available. Model inference and external API latency still contribute to request time.

## Setup

Use Python 3.11 or newer and Windows PowerShell:

```powershell
py -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Edit `.env` before starting the application. Use a unique `DJANGO_SECRET_KEY`; set `DJANGO_DEBUG=True` and remove `DATABASE_URL` for local SQLite development, or configure the deployment values described below.

| Variable | Purpose |
|---|---|
| `DJANGO_SECRET_KEY` | Django signing key |
| `DJANGO_DEBUG` | `True` for local development; `False` for deployment |
| `DJANGO_ALLOWED_HOSTS` | Comma-separated host names |
| `DJANGO_CSRF_TRUSTED_ORIGINS` | Comma-separated trusted origins including `https://` |
| `DATABASE_URL` | PostgreSQL URL in deployment; omitted locally to use SQLite |
| `EMBEDDING_MODEL` | Sentence-Transformers embedding model ID |
| `RERANKER_MODEL` | Cross-Encoder relevance model ID |
| `LLM_API_KEY` | Provider key; do not commit it |
| `LLM_BASE_URL` | OpenAI-compatible API URL |
| `LLM_MODEL` | Provider model ID |
| `EVALUATOR_LLM_API_KEY` | Optional separate judge key; falls back to `LLM_API_KEY` |
| `EVALUATOR_LLM_BASE_URL` | Optional judge endpoint; falls back to `LLM_BASE_URL` |
| `EVALUATOR_LLM_MODEL` | Optional separate judge model; falls back to `LLM_MODEL` |

The evaluator uses the OpenAI-compatible chat-completions interface. Configure its model, endpoint, and key independently when the provider supports it. If an evaluator variable is unset, the matching answer-provider setting is used and the saved evaluation records this fallback; a separate evaluator is never claimed unless `EVALUATOR_LLM_MODEL` is set. The legacy `OPENAI_API_KEY` is not read by this project.

Apply additive schema migrations and start the application:

```powershell
python manage.py migrate
python manage.py check
python manage.py runserver
```

The dashboard is at `http://127.0.0.1:8000/`. Admin is at `/admin/`. Do not replace or reset the database to apply migrations.

### Production deployment settings

Set `DJANGO_DEBUG=False`, a unique secret, the deployment host names, HTTPS CSRF origins, and a PostgreSQL `DATABASE_URL`. Production settings enable HTTPS redirects, secure session/CSRF cookies, and one-year HSTS by default. HSTS includes subdomains and requests preload enrollment; use this only when every subdomain is HTTPS-only and the domain owner intends the long-lived preload policy. `DJANGO_SECURE_PROXY_SSL_HEADER=True` is only appropriate behind a trusted TLS-terminating proxy that overwrites `X-Forwarded-Proto`; otherwise leave it disabled.

Before deployment, run:

```powershell
python manage.py check --deploy
python manage.py makemigrations --check --dry-run
python manage.py migrate
python manage.py collectstatic --noinput
```

Serve `STATIC_ROOT` and uploaded media through a configured reverse proxy or storage service; Django's development server is not a production static/media server. Keep database credentials, provider keys, and `.env` out of source control. The application raises a clear configuration error when the production secret or database URL is missing.

## Uploading documents

Use the dashboard at `/documents/` to upload `.pdf`, `.docx`, and `.txt` files and review the document title, type, upload date, and ingestion status. Ingestion extracts text, creates overlapping word chunks, and stores the embedding for each chunk. The dashboard uploads through the existing `/api/document/` endpoint; the API remains available for application clients. In production the endpoint responds with JSON rather than rendering the browsable API; local development retains the DRF browsable renderer.

Uploads are processed synchronously by the current ingestion path. The saved status can be `uploaded`, `processing`, `processed`, or `failed`; processing failures are returned to the dashboard with an error message and the failed document remains listed for troubleshooting.

## Querying

The dashboard supports Normal RAG, Token-Diet, or side-by-side comparison. Its query API is `POST /api/query/` with JSON such as:

```json
{"query": "What is RAG?", "mode": "compare", "top_k": 5}
```

Valid modes are `normal`, `token_diet`, and `compare`; `top_k` is an integer from 1 through 20. The endpoint uses CSRF protection. Query history is stored locally in the Django database and can be filtered at `/api/history/?q=...`.

## Metrics

- **Context token estimate:** whitespace-separated word count of retrieved or compressed chunk text. It is an estimate, not the provider tokenizer count.
- **Tokens saved, compression ratio, and reduction:** computed from those context estimates. A negative reduction is possible if formatting makes the compressed text longer; empty original context returns a zero ratio.
- **Prompt, completion, and total tokens:** provider-reported usage when available. These include prompt framing, not just retrieved context.
- **Latency:** retrieval, compression (with scoring/filtering/redundancy subtimings), LLM generation, and end-to-end wall time are measured separately with `perf_counter`.
- **TTFT:** marked “Not supported”; generation currently uses non-streaming API calls.
- **Answer quality:** LLM-as-a-Judge scores are stored separately from manual reviews. Scores do not imply certainty; inspect the answer, source, explanations, warnings, and evaluator metadata when validating results.

The Normal RAG and Token-Diet prompt token values come from separate provider calls. Context counts should not be confused with provider usage.

## Evaluation dataset and benchmark

`rag/data/evaluation_questions.json` contains 30 questions linked to documents inspected in the existing database, including an unanswerable question. Expected answers are references for manual assessment and are not used as generated ground truth.

Run the complete dataset (each question runs independently through each pipeline):

```powershell
python manage.py run_benchmark
```

Useful options:

```powershell
python manage.py run_benchmark --limit 5 --top-k 3
python manage.py run_benchmark --question-id rag-001 --question-id rag-030 --repeats 2
python manage.py run_benchmark --top-k 10 --relevance-threshold 0.0 --redundancy-threshold 0.70
```

Each run is persisted as `BenchmarkRun`/`BenchmarkResult` records and exported to uniquely named timestamped CSV and JSON files in `benchmark_results/`. A failed pipeline for one question is recorded and does not prevent subsequent questions from running. Aggregate reductions are calculated from the total token counts; average reductions are the mean of per-question percentages.

The dashboard charts use actual stored results from the latest benchmark run: provider-reported prompt and total tokens and measured end-to-end response latency. Prompt reduction uses `(Normal prompt tokens - Token-Diet prompt tokens) / Normal prompt tokens * 100`; zero or unavailable measurements are omitted or shown as unavailable. Compression time is not used as end-to-end latency, and TTFT remains unsupported. Charts refresh automatically from the latest run while the dashboard is open. Run benchmarks only when the configured LLM endpoint is available; requests can incur provider charges and normal latency depends heavily on network and model service.

## Automated answer-quality evaluation

The judge evaluates saved benchmark answers only; it is not called for ordinary dashboard queries and it never changes or regenerates either answer. For each completed benchmark result it makes one independent judge request per answer, using the same question, reference answer (if present), original retrieved source context, instructions, and rubric. The evaluator sees one answer at a time without its pipeline identity. Evaluation status and errors are stored separately from `manual_evaluation`; retrying an evaluation updates the same benchmark result and preserves any manual review.

The four criteria are scored from 1 to 5:

- **Correctness:** factual accuracy compared with the reference answer when available and the source evidence.
- **Relevance:** whether the response directly addresses the question without irrelevant content.
- **Completeness:** whether important information is included; unnecessary length earns no additional credit.
- **Faithfulness:** whether claims are supported by the supplied source context.

Each score has a short explanation. The judge must return valid JSON; malformed JSON, missing explanations, non-numeric or out-of-range scores, and provider errors are recorded as evaluation failures rather than replaced with invented values. A successful result stores the model identifier, whether evaluator configuration fell back to the answer provider, rubric version, evaluation timestamp, source-context SHA-256, per-metric explanations, and warnings. Scores are calculated as the mean of the four validated metric values.

Run a benchmark, then evaluate its stored answers:

```powershell
python manage.py run_benchmark
python manage.py evaluate_benchmark --run-id 1
```

Select one question (all repeats of its ID in the run) or one exact stored result:

```powershell
python manage.py evaluate_benchmark --run-id 1 --question-id rag-001
python manage.py evaluate_benchmark --run-id 1 --result-id 42
```

Successful evaluations are not called again by default. Failed or skipped results can be retried by running the same command; use `--force` to re-evaluate successful results. Results with incomplete pipeline answers are marked skipped. Evaluation errors never remove or alter the benchmark answers. Evaluation records remain available in Django Admin; the current dashboard focuses on benchmark performance and does not display the removed Answer Quality card. Manual evaluation remains available in Django Admin and is not mixed into automated averages.

LLM-as-a-Judge is an imperfect, model-dependent assessment and can be inconsistent or biased. A reference answer can itself be incomplete, and a judge may miss errors or reward plausible unsupported claims. Review explanations and warnings, keep a separate evaluator where possible, and manually validate a sample in Django Admin. Automated scores are comparative evidence, not proof of answer quality.

## Benchmark results

On 2026-12-14, the complete 30-question dataset was run through both pipelines using the configured provider, top-k 5, relevance threshold 0.0, and redundancy threshold 0.70. This is one local run, not a statistically controlled speed claim:

| Metric | Measured result |
|---|---:|
| Questions | 30 |
| Both pipelines returned answers | 28 |
| Pipeline failures | 0 |
| Token-Diet empty contexts | 2 |
| Average prompt-token reduction (mean of 28 per-question percentages) | 49.62% |
| Aggregate prompt-token reduction (sum of 21,860 vs 11,024 provider prompt tokens) | 49.57% |
| Average total-token reduction (mean of 28 per-question percentages) | 31.01% |
| Aggregate total-token reduction (sum of 38,249 vs 25,908 provider total tokens) | 32.26% |
| Average Normal RAG end-to-end time (all 30) | 5.561 s |
| Average Token-Diet end-to-end time (all 30, including 2 empty-context returns) | 4.637 s |
| Average Normal RAG end-to-end time (28 answered by both) | 5.783 s |
| Average Token-Diet end-to-end time (28 answered by both) | 4.955 s |
| Token-Diet compression time | 0.240 s average |
| Token-Diet LLM generation time | 4.381 s average |
| Answer-quality score | N/A; manual review has not been completed |
| TTFT | Not supported |

Although Token-Diet's measured mean was lower in this particular run, do not interpret this as evidence it is generally faster: the run includes local model warm-up effects, external provider/network variance, and empty-context returns that skip generation. The checked-in `benchmark_results/token_diet_benchmark.csv` is a separate prior 10-question run. Current timestamped CSV and JSON exports are in `benchmark_results/`.

### Manual quality review

Open a benchmark result in Django Admin and enter both pipeline evaluations in `manual_evaluation`:

```json
{
  "normal": {
    "correctness": 4,
    "relevance": 4,
    "completeness": 3,
    "faithfulness": 5,
    "explanation": "Grounded in the cited context."
  },
  "diet": {
    "correctness": 4,
    "relevance": 4,
    "completeness": 4,
    "faithfulness": 4,
    "explanation": "Key facts retained."
  }
}
```

Each criterion must be a human-entered score from 0 to 5. The overall score is the mean of the four criteria. These manual records remain available in Django Admin and are kept distinct from automated judge scores in the dashboard.

## Tests and checks

```powershell
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test
```

For deployment, also run `python manage.py check --deploy` with production-like environment values. Tests cover PDF/DOCX/TXT ingestion and failures, CSRF-protected uploads and query flows, pipeline fallback behavior, query-history deduplication, benchmark summaries and empty states. Model inference and LLM calls are mocked; a live benchmark requires provider credentials and sends prompts to the configured endpoint.

## Limitations and future work

- Context estimates count whitespace-delimited words rather than using the provider's model tokenizer.
- Streaming and TTFT measurement are not implemented.
- LLM-as-a-Judge scores depend on the configured model and prompt; they are not ground truth and require human spot checks.
- Retrieval computes cosine similarity against the current SQLite chunk set and is suitable for this prototype's scale, not a large corpus.
- Compression adds local scoring/inference overhead; lower input tokens do not guarantee lower end-to-end latency.
- Consider adding a model-appropriate tokenizer, controlled streaming measurements, validated reviewer score forms, and broader benchmark runs before making quality or speed claims.
