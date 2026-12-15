# Backend Error Handling

## Shared HTTP Error Shape

Every documented `4xx`/`5xx` browser API response uses `ApiError`:

```json
{ "code": "stable_snake_case", "message": "Safe caller-facing text", "retryable": false }
```

All error responses carry `Cache-Control: no-store` via `error()` in `app.py`.

## Registered Exception Handlers (`app.py`)

- `WorkflowFailure` → mapped directly to `error(status, code, message, retryable=...)`.
- `ComfyFailure` → same, optionally merging safe `exception.extra` fields.
- `RequestValidationError` → returns generic `422 validation_error` ("Invalid request")
  by default so invalid tokens, prompts, or payloads are never echoed back.
  Explicit owner-input exceptions return bounded (`<= 500` chars) field locations
  without echoing secrets:
  - `/api/dataset-recipes*` → `recipe_invalid`
  - tag-filter routes → `tag_filter_invalid` (with 1-based `pattern_no`)
  - `POST /api/dataset-review-requests` → `review_request_invalid` (with first
    100 invalid 1-based `items` and `invalid_count`)
- `sqlite3.Error` → `503 not_ready` (`"Database unavailable"`, `retryable=True`).
- `HTTPException` → mapped to `ApiError` with safe status/message.

## Domain & Provider Failures

- Never expose raw upstream HTTP bodies, stack traces, file paths, tokens,
  consent URLs, or database strings in API responses.
- Never catch and silently swallow failures in paid provider calls or
  reconciliation paths; mark uncertain outcomes explicitly and require an
  explicit user retry (never auto-retry uncertain paid calls).
- Deploy scripts (`deploy/redeploy.py`) raise `DeployError` with safe summaries
  and suppress captured child output that may include credentials or paths.
