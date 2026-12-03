# Recorded provider streams

Real streams, recorded with `curl` against the vendor API and kept as they were sent (the chunk
structure is the point; nothing was edited). They hold no key (the key is a request header) and
no tenant data: the prompts were generic.

| File | Vendor | Recorded | What it shows |
|---|---|---|---|
| `gemini_plain_text.sse` | Gemini `streamGenerateContent?alt=sse`, `gemini-3.5-flash-lite` | 2026-12-03 | `usageMetadata` arrives in **every** chunk; `finishReason` only in the last (AT2-06, D10-c) |
