# Backend Logging Guidelines

## Logger Convention

Use standard-library module-level loggers:

```python
import logging

logger = logging.getLogger(__name__)
```

## Privacy & Secret Redaction (Mandatory)

Never log, print, or emit to stdout/stderr:

- Stored prompts, captions, prompt snapshots, design notes, recipe JSON, or
  user-submitted advice text/outputs.
- Access tokens, session cookies, API keys (`NAI_*`, `OPENAI_API_KEY`,
  `CODEX_API_KEY`), OAuth consent URLs, SSH private keys, or raw provider
  request/response payloads.
- Image bytes, base64 payloads, or decoded training-set contents.

Allowed in logs: operation IDs, job/run IDs, non-secret status transitions,
numeric counts, byte sizes, durations, HTTP status codes, and sanitized error
codes (for example, Gemini block reason enums or timeout classification).

## Levels

- `INFO`: lifecycle transitions (startup, shutdown, durable run/training state
  changes, reconciliation summaries).
- `WARNING`: recoverable/expected external issues (transient provider outage,
  upstream 429, bounded retry skipped, stale-lock cleanup).
- `ERROR`: unexpected internal failures or unrecoverable I/O errors; avoid
  `logger.exception` if the exception message or locals can contain private
  inputs or upstream bodies.
