# Vision API integration

The AI model only reports observations. All accept/reject logic is local and deterministic.

## Common request structure (all providers)

- A. `STATIC_RULES` (`prompts/templates.py`, version `PROMPT_VERSION`, SHA-256 `RULES_HASH`).
- B. Reference structural context: device type, row names, position counts, reading order. Expected labels
  are deliberately withheld (blind transcription avoids OCR bias).
- C. Dynamic: crop ID, ROI type, mark list (or mark coordinates when Set-of-Mark is disabled) + image.
- Response contract: `{"observations":[{"mark","status","detected_label","terminal_label","orientation","issue"}]}`
  validated by `verification/schema.py` (strict types, no extra fields, exact mark set).

## Abby (ABB gateway) - `providers/abby.py`

- `POST {ABBY_BASE_URL}{ABBY_CHAT_PATH}` with `{ABBY_AUTH_HEADER}: {ABBY_AUTH_SCHEME} {ABBY_API_KEY}`.
- Image part `abby_file`: `{"type":"file","url":<raw base64>,"mime_type","media_type","filename"}`,
  reconstructed from the description of the original prototype. The original repository could not be
  retrieved, so this format is UNVERIFIED; confirm it in the Abby documentation.
  Alternative `openai_url` data-URL format is configurable.
- `response_format: {"type":"json_object"}` by default; `json_schema` (strict) only if configured;
  if the gateway rejects `response_format`, the request is repeated without it (local validation unchanged).
- No native Gemini parameters are sent. `reasoning_effort` only if `ABBY_REASONING_EFFORT` is set.
- Caching: no explicit cache API is known for Abby; the stable prefix allows any gateway-side
  implicit caching, and `usage.prompt_tokens_details.cached_tokens` is recorded if returned.
- Errors: 401/403 permanent (no retry); 429 rate limit (Retry-After honoured); 408/409/425/5xx and
  transport errors transient; other 4xx permanent. `X-Correlation-ID` header per request (configurable).
- Not verified in this build (no ABB network access): endpoint path, model IDs, JSON-schema support,
  cached-token reporting, image payload format. Confirm them with the Abby developer documentation.

## Native Gemini - `providers/gemini.py`

- Official SDK `google-genai`: `client.aio.models.generate_content(model, contents, config)`.
- `GenerateContentConfig(temperature=0, response_mime_type="application/json",
  response_json_schema=<schema with mark enum>, system_instruction | cached_content, thinking_config)`.
- Thinking is model-specific: `GEMINI_THINKING_LEVEL` (e.g. LOW / MINIMAL where supported) or
  `GEMINI_THINKING_BUDGET`; neither set = model default. Google documents that some models reject
  `thinking_budget` or `MINIMAL` with HTTP 400 - this surfaces as a permanent configuration error.
- Caching: implicit caching is automatic on supported models when prefixes are identical (A+B first).
  Explicit caching (`client.aio.caches.create`) only when `GEMINI_EXPLICIT_CACHE=true`; the prefix is
  measured with `count_tokens` and skipped (not padded) if below `GEMINI_CACHE_MIN_TOKENS` (model-specific;
  Google documents 4,096 tokens for current models - verify for your model). Cache key = SHA-256(provider,
  model, prompt version, rules hash, reference hash, context hash); TTL `GEMINI_CACHE_TTL_S`; old entries
  for the same reference scope are deleted when any key component changes. With the bundled rules the
  A+B prefix is far below 4,096 tokens, so explicit caching will normally be skipped and recorded as such.
- Usage recorded: `prompt_token_count`, `candidates_token_count`, `cached_content_token_count`,
  `thoughts_token_count`.
- Tested against a fake SDK only; live behaviour not verified in this build.

## Mock - `providers/mock.py`

Deterministic, offline. Reads `<image>.truth.json` sidecars of synthetic images; without a sidecar every
mark is UNREADABLE. Scenarios: `truth, invalid_response, timeout, rate_limit_then_ok, server_error,
auth_error, missing_mark, duplicate_mark, all_unreadable`. Always `simulated=true`; rejected in production.

## Concurrency and retries - `verification/runner.py`

Bounded queue -> worker pool -> semaphore (`MAX_CONCURRENCY`, default 3) around the provider call only.
Per-request timeout, overall deadline, exponential backoff with jitter, Retry-After and a shared
rate-limit pause, cooperative cancellation, `INVALID_RESPONSE_RETRIES` for malformed output.
Results are returned in request order. A failed crop never yields PASS.
