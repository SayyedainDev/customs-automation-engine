# Pipeline Hardening Changes (`fix/pipeline-hardening`)

Branch created from `main` (`e7d32eb`). `main` was not modified. No `.env` or secret files were committed.

---

## 1. Before vs After: Golden Set Results (`tests/golden_rag_set.json`)

- **Before** (direct pipeline, untouched baseline): **4/14** end-to-end (`chunk=8/14`, `answer=6/14`)
- **After** (live FastAPI HTTP `POST /api/v1/customs-chat/messages` against 22-source / 8,910-vector SQLite DB): **14/14** end-to-end (`chunk=14/14`, `answer=14/14`, `0` guard violations)

| ID | Question | Before | After |
| --- | --- | --- | --- |
| D1 | Within how many days of arrival must travelers register mobile devices brought in accompanied baggage in DIRBS? | FAIL (`GENERAL`, chunk=yes) | PASS (`GROUNDED`, chunk=yes) |
| D2 | What percentage security deposit with the State Bank of Pakistan is required under SRO 2486(I)/2025? | PASS (`GROUNDED`, chunk=yes) | PASS (`GROUNDED`, chunk=yes) |
| D3 | What is the maximum age of cars and other vehicles imported under the Transfer of Residence Scheme? | PASS (`GROUNDED`, chunk=yes) | PASS (`GROUNDED`, chunk=yes) |
| D4 | How many mobile devices can an individual passenger register within a year in DIRBS according to PTA policy? | PASS (`GROUNDED`, chunk=yes) | PASS (`GROUNDED`, chunk=yes) |
| D5 | What percentage of new raw materials can EFS users acquire without prior approval from the Regulatory Collector or IOCO? | PASS (`GROUNDED`, chunk=yes) | PASS (`GROUNDED`, chunk=yes) |
| P1 | Compare the minimum days I must live abroad to bring a car under Personal Baggage versus Transfer of Residence. | FAIL (`REFUSAL`, chunk=yes) | PASS (`GROUNDED`, chunk=yes) |
| P2 | What happens to my bank deposit if I export only half of my contracted raw cotton within six months? | FAIL (`GENERAL`, chunk=no) | PASS (`GROUNDED`, chunk=yes) |
| P3 | If an overseas Pakistani visits home for a short holiday with two phones, can both phones use temporary registration without paying customs tax? | FAIL (`REFUSAL`, chunk=no) | PASS (`GROUNDED`, chunk=yes) |
| C1-T1 | Tell me about the Export Facilitation Scheme under SRO 957(I)/2021. | FAIL (`GENERAL`, chunk=yes) | PASS (`GROUNDED`, chunk=yes) |
| C1-T2 | What are its limitations? | FAIL (`OUT_OF_SCOPE`, chunk=no) | PASS (`GROUNDED`, chunk=yes) |
| C2-T1 | What are the rules for exporting raw cotton under SRO 2486(I)/2025? | FAIL (`REFUSAL`, chunk=no) | PASS (`GROUNDED`, chunk=yes) |
| C2-T2 | What happens if I miss the deadline for it? | FAIL (`OUT_OF_SCOPE`, chunk=no) | PASS (`GROUNDED`, chunk=yes) |
| C3-T1 | How does the Transfer of Residence vehicle import scheme work? | FAIL (`GENERAL`, chunk=yes) | PASS (`GROUNDED`, chunk=yes) |
| C3-T2 | What is the age limit for it? | FAIL (`OUT_OF_SCOPE`, chunk=no) | PASS (`GROUNDED`, chunk=yes) |
| **Total** | **14 turns (5 direct, 3 paraphrase, 3 two-turn chats)** | **4/14 (chunk 8/14, ans 6/14)** | **14/14 (chunk 14/14, ans 14/14)** |

**Verified Checks:**
- Backend + Spec Tree `pytest -c pyproject.toml`: **1,508 passed, 0 failed** (including real local Tesseract 5.3.0 OCR integration tests and the 6 new regression tests)
- Frontend `vitest`: **6 passed, 0 failed** (**1,514 total automated tests**)
- Static gates: `ruff check` clean, `mypy` **0 errors** across 196 source files, `spx config validate` + `spx validation markdown spx/` clean, `tsc --noEmit && vite build` clean
- Live HTTP smoke checks on `http://127.0.0.1:8012`: `GET /health` 200 OK, `GET /health/database` 200 connected, `GET /app/` 200 OK, SSE `POST /api/v1/customs-chat/messages` emitted live `stage` / `meta` / `token` events

---

## 2. What Was Broken and What Changed

- `tests/golden_rag_set.json` (`fcefdb4`): Added 14-turn golden evaluation set grounded in actual indexed documents (5 direct, 3 paraphrase, 3 two-turn follow-up conversations).
- `backend/app/services/regulatory/chunking.py` (`2eb8499`): Added 120-char child chunk overlap, merged orphan trailing fragments under 80 chars, and replaced PDF private-use bullet glyphs (`\uf000`–`\uf8ff`) with `- `.
- `backend/app/services/regulatory/ingestion.py`, `backend/app/services/regulatory/vector_store.py`, `backend/app/core/config.py` (`2eb8499`): Bumped `INGESTION_VERSION` to `regulatory-ingest-v2` and checked it before skipping re-ingestion/re-embedding; aligned default embedding model to `sentence-transformers/all-MiniLM-L6-v2` (8,910 child vectors across 22 sources).
- `backend/app/services/regulatory/retrieval.py` (`9b872c0`): Made cotton+deposit intent detection order-independent, indexed `source_document`/`sro_number`/`section` in BM25, and rescued chunks matching an explicitly named SRO so `rerank_top_n` never drops them.
- `backend/app/services/customs_chat/knowledge/retriever.py`, `backend/app/services/customs_chat/pipeline.py`, `backend/app/services/customs_chat/knowledge/tariff_lookup.py` (`9b872c0`): Raised per-query candidate pool from 15 to 30, always searched the anchor question alongside rewritten queries, replaced generic `max(lexical_relevance_score)` sorting with anchor-weighted fusion, resolved unambiguous textile products (`raw cotton` → `52010090`), and stopped tariff lookup from hijacking Fifth Schedule concession comparisons or matching `"used on motor cars"` accessories.
- `backend/app/services/customs_chat/pipeline.py`, `backend/app/services/customs_chat/understanding/rewriter.py`, `backend/app/services/customs_chat/generation/prompts.py`, `backend/app/services/customs_chat/guards/scope_vocab.py`, `backend/app/services/customs_chat/memory/history.py`, `backend/app/api/routes/customs_chat.py`, `frontend/src/pages/CustomsChatPage.tsx` (`6bc6837`): Rewrote follow-up turns *before* scope classification so `"What are its limitations?"` / `"What is the age limit for it?"` stop failing as `OUT_OF_SCOPE`, added deterministic fallback rewriting when Groq is offline, added `efs`/`ioco`/`dirbs`/`pta` scope anchors, added deterministic role tie-breaking on timestamp ordering, and persisted `conversationId` per scope in `sessionStorage` with a `"New chat"` button.
- `backend/app/services/customs_chat/pipeline.py`, `backend/app/services/customs_chat/guards/claims.py`, `backend/app/services/customs_chat/guards/output_guard.py`, `backend/app/services/customs_chat/generation/prompts.py`, `backend/app/core/config.py` (`fe2bf10`): Stopped inferred history HS codes from hijacking deadline questions into tariff lookup, passed full citation headers to `output_guard`, matched dotted `S.R.O.` with dotless `SRO`, expanded word-spelled/parenthesized statutory numbers (`sixty (60) days`, `ten per cent`, `one hundred and eighty days`), ignored banned legalese inside short verbatim quotes, required explicit source citations in the prompt, and defaulted `customs_chat_enable_verifier` to `False` to cut per-turn Groq usage in half.
- `backend/app/core/config.py`, `backend/app/core/database.py`, `backend/app/api/routes/customs_chat.py`, `backend/app/schemas/customs_chat.py`, `backend/app/services/customs_chat/groq_support.py`, `backend/app/services/customs_chat/generation/answerer.py`, `backend/app/services/customs_chat/understanding/rewriter.py`, `backend/app/services/customs_chat/guards/scope_router.py`, `backend/app/services/document_upload_service.py`, `backend/app/main.py` (`f3ef0f1`): Loaded `backend/.env` relative to `config.py` regardless of working directory, enabled SQLite `check_same_thread=False`, gave SSE streaming worker threads their own SQLAlchemy `Session`, stripped whitespace and rejected blank chat messages with HTTP 422, added bounded short (`<=12s`) per-minute Groq 429 retry-after backoff, added 3rd-tier rate-limit fallback `qwen/qwen3.8-27b` (capped at `600` output tokens for Groq's `1,000` OTPM free-tier limit), moved sync upload validation/writes into `asyncio.to_thread` while keeping test monkeypatch compatibility, and added a global HTTP 503 handler for uncaught database `OperationalError`/`InterfaceError` without leaking credentials.
- `README.md`, `backend/.env.example`, `backend/app/api/routes/customs_chat.py` (`3d94511`): Updated stale references (`10 sources` / `6,870 vectors` / `BGE-Small` / `7,636 tariff lines` / `enable_verifier=true` / `.venv` path / outdated import coverage text / test counts) to match actual code (`22 sources`, `8,910 vectors`, `sentence-transformers/all-MiniLM-L6-v2`, `7,591 tariff lines`, `enable_verifier=false`, `backend/.venv`, `1,514` passing tests, `196` mypy files).
- `backend/app/services/customs_chat/knowledge/retriever.py`, `backend/app/services/customs_chat/guards/claims.py`, `backend/app/services/extraction/ocr_extractor.py`, `backend/tests/unit/test_golden_rag_set.py` (`4a44df6`): Added 6 regression tests covering schema + Stages A–E; fixed bare `"sro"` token matching inside `_anchor_content_relevance` and prioritized exact named SRO matches in fusion ordering; fixed greedy plural unit matching in `_PAREN_NUM_UNIT_RE` (`sixty (60) days` → `60 days`); resolved `backend/`-relative `CUSTOMS_OCR_EXECUTABLE` paths in `ocr_extractor.py` so OCR works from repo root as well as `backend/`.

---

## 3. Still Broken or UNVERIFIED

- **Full `docker compose up --build` cold-boot & Render/Neon cloud deploy: UNVERIFIED** in this local run. Container packaging (`Dockerfile`, `Dockerfile.render`, `.dockerignore`, `render.yaml`) passed `test_render_neon_deployment.py`, and the built Vite frontend + live FastAPI Uvicorn server were tested directly over HTTP against the 22-source SQLite DB, but full Docker image builds and remote Render/Neon redeployment were not executed here.
- **Unindexed regulatory documents remain missing on disk**: As listed on `GET /api/v1/customs-chat/coverage`, the full Import Policy Order 2022 PDF, image-only Baggage Rules SRO 666(I)/2006 (no OCR text), courier SRO 1360(I)/2010, individual Valuation Rulings, and textile duty-drawback SROs are not indexed. Questions about those will still correctly answer that the source is not indexed.
- **Groq free-tier rate limits remain an external ceiling**: `openai/gpt-oss-120b` and `openai/gpt-oss-20b` each cap at `100` requests/day and `200,000` tokens/day, and `qwen/qwen3.8-27b` caps at `1,000` output tokens/minute. The 3-tier fallback handles individual model throttling, but sustained heavy traffic requires a paid Groq tier.
- **Minor pre-existing `mypy` note**: `backend/app/mcp_server.py:32` emits an informational `annotation-unchecked` note (not an error; 0 mypy issues).

---

## 4. Defaults Chosen Where Ambiguous

- **Embedding model default (`sentence-transformers/all-MiniLM-L6-v2`)**: Aligned `config.py` and `backend/.env.example` with `backend/.env`, the local HuggingFace cache, and existing retrieval tests instead of uncached `BAAI/bge-small-en-v1.5`.
- **LLM output verifier default (`CUSTOMS_CHAT_ENABLE_VERIFIER=false`)**: Deterministic `output_guard` (`claims.py`) already verifies percentages, durations, currency amounts, SROs, rules/sections, and HS codes without spending a second Groq call per turn under free-tier limits.
- **3rd-tier Groq fallback (`qwen/qwen3.8-27b`, capped at `600` output tokens)**: Chosen from live available org models because it has its own fresh quota pool and supports JSON object mode; the `600`-token ceiling stays safely under Groq's `1,000` OTPM limit.
- **Frontend chat persistence (`sessionStorage` per scope)**: Preserves `conversationId` across tab refreshes (for general chat and each shipment separately) while starting fresh in a new browser session, paired with a `"New chat"` reset button.
