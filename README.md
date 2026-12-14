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
- SQLite database at `db.sqlite3` by default; document records and embeddings remain in their existing models.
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

Edit `.env` and set a secret `DJANGO_SECRET_KEY` and the provider values:

| Variable | Purpose |
|---|---|
| `DJANGO_SECRET_KEY` | Django signing key |
| `DJANGO_DEBUG` | `True` for local development |
| `DJANGO_ALLOWED_HOSTS` | Comma-separated host names |
| `LLM_API_KEY` | Provider key; do not commit it |
| `LLM_BASE_URL` | OpenAI-compatible API URL |
| `LLM_MODEL` | Provider model ID |

`DB_*` names remain in the example for compatibility with custom configurations; the current default `config/settings.py` uses SQLite and does not read them. The legacy `OPENAI_API_KEY` is not read by this project.

Apply additive schema migrations and start the application:

```powershell
python manage.py migrate
python manage.py check
python manage.py runserver
```

The dashboard is at `http://127.0.0.1:8000/`. Admin is at `/admin/`. Do not replace or reset the database to apply migrations.

## Uploading documents

Use the document API at `/api/document/` (or Django Admin) to upload `.pdf`, `.docx`, and `.txt` files. Ingestion extracts text, creates overlapping word chunks, and stores the embedding for each chunk. The dashboard shows document status, type, upload date, and chunk count.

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
- **Quality:** no LLM judge is configured. Each saved benchmark result is marked for manual review; scores must not be inferred from token savings. Reviewers can enter evaluation data in Django Admin.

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

The dashboard charts use results from the latest stored benchmark run. The charts gracefully show no data before a run. Run benchmarks only when the configured LLM endpoint is available; requests can incur provider charges and normal latency depends heavily on network and model service.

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

Each criterion must be a human-entered score from 0 to 5. The overall score is the mean of the four criteria. The dashboard then reports the mean of reviewed Normal RAG and Token-Diet scores and flags question IDs where the Token-Diet score is lower.

## Tests and checks

```powershell
python manage.py check
python manage.py makemigrations --check --dry-run
python manage.py test
```

The test suite mocks model inference and LLM calls. A live benchmark requires provider credentials and sends prompts to the configured endpoint.

## Limitations and future work

- Context estimates count whitespace-delimited words rather than using the provider's model tokenizer.
- Streaming and TTFT measurement are not implemented.
- Quality evaluation is manual; no automated correctness, relevance, completeness, or faithfulness scores are asserted.
- Retrieval computes cosine similarity against the current SQLite chunk set and is suitable for this prototype's scale, not a large corpus.
- Compression adds local scoring/inference overhead; lower input tokens do not guarantee lower end-to-end latency.
- Consider adding a model-appropriate tokenizer, controlled streaming measurements, validated reviewer score forms, and broader benchmark runs before making quality or speed claims.
