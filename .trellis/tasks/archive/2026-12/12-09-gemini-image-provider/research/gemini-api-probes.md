# Gemini image API — verified facts (2026-12-09)

All probes went through the Tokyo relay with synthetic prompts / a synthetic
64x64 solid-colour PNG reference. No real data was sent.

## Relay

- Base URL `https://tokyo-mcp.fsstudy.com.cn/gemini` + official path
  (`/v1beta/models/<model>:generateContent`). nginx on the Tokyo host
  (34.180.70.0) injects `x-goog-api-key`; the Google key never leaves that host.
- Caller auth: `Authorization: Bearer <relay token>`. Token + URL live in
  `/etc/novelai/gemini-relay.env` on the project server (root 600) as
  `NAI_GEMINI_RELAY_URL` / `NAI_GEMINI_RELAY_TOKEN`; not yet loaded by
  `novelai-api.service`.
- Relay returns 401 without token, 404 outside `/(upload/)?v1(beta|alpha)?/`,
  400 when `?key=` is present. Timeouts 600 s, no buffering.

## Models (listModels, 68 total) — image-capable

`gemini-3.1-flash-image` (operator default), `gemini-3.1-flash-image-preview`,
`gemini-3.1-flash-lite-image`, `gemini-3-pro-image`, `gemini-3-pro-image-preview`,
`gemini-2.5-flash-image`.

## Request / response shape (gemini-3.1-flash-image)

- Request: `contents[0].parts` = `inlineData{mimeType,data(base64)}` per
  reference image + one `text` part; `generationConfig.responseModalities=["IMAGE"]`,
  `generationConfig.imageConfig = {aspectRatio, imageSize}`.
- `aspectRatio` must be one of `1:1 1:4 1:8 2:3 3:2 3:4 4:1 4:3 4:5 5:4 8:1 9:16 16:9 21:9`
  (400 INVALID_ARGUMENT otherwise — free).
- `imageSize "1K"` + `2:3` → **848x1264**.
- **One image per call**: `candidateCount: 2` → 400 "Multiple candidates is
  not enabled for this model". `n` samples therefore = n calls.
- **Output is always JPEG** (`image/jpeg`); `imageConfig.outputMimeType` is
  rejected (400 unknown field). PNG pipeline needs server-side conversion
  (Pillow is already a dependency).
- Image part carries a large `thoughtSignature` (response ~1.4 MB for a
  243 KiB JPEG). Text-only prompt: 0.94 MB. Keep response cap ≥ 32 MB.
- Latency ~9–11 s per image from the project server.
- Billing: before billing was enabled, image models returned 429
  `RESOURCE_EXHAUSTED` with quota id `...FreeTier` limit 0 — map 429 with
  "quota" to insufficient-balance-like code, plain 429 to rate limited.
- Usage example: prompt 279 tokens (1 ref + short text), output ~1300 tokens.

## Not probed (from public docs, verify via fake-transport tests only)

- Safety: `promptFeedback.blockReason` (prompt blocked, no candidates) and
  candidate `finishReason` in {`SAFETY`, `IMAGE_SAFETY`, `PROHIBITED_CONTENT`,
  `BLOCKLIST`, `SPII`, `RECITATION`, `IMAGE_PROHIBITED_CONTENT`,
  `IMAGE_RECITATION`, `NO_IMAGE`, `IMAGE_OTHER`} → content-policy / no-image.
- HTTP errors: 400 INVALID_ARGUMENT, 403 PERMISSION_DENIED, 429
  RESOURCE_EXHAUSTED, 500 INTERNAL, 503 UNAVAILABLE, 504 DEADLINE_EXCEEDED.
