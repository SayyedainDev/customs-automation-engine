# Pipeline Hardening Changes (`fix/pipeline-hardening`)

Branch created from `main` (`e7d32eb`). `main` was not modified. No `.env` or secret files were committed.

---

## 1. Before vs After: Golden Set Results (`tests/golden_rag_set.json`)

- **Before** (direct pipeline, untouched baseline): **4/14** end-to-end (`chunk=8/14`, `answer=6/14`)
- **After** (live FastAPI HTTP `POST /api/v1/customs-chat/messages` against official indexed corpus): **14/14** end-to-end (`chunk=14/14`, `answer=14/14`, `0` guard violations)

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

**Verified Checks (Updated):**
- **Backend + Spec Tree `pytest -c pyproject.toml`**: **1,509 passed, 0 failed** (including real local Tesseract 5.3.0 OCR integration tests and expanded golden/deployment regression tests)
- **Frontend `vitest`**: **6 passed, 0 failed** (**1,515 total automated tests**)
- **Static gates**: `ruff check` clean, `mypy` **0 errors and 0 notes** across 196 source files, `spx config validate` + `spx validation markdown spx/` clean, `tsc --noEmit && vite build` clean
- **Live HTTP verification** (`http://127.0.0.1:8012`): `GET /health` 200 OK, `GET /health/database` 200 connected, `GET /app/` 200 OK, SSE streaming emitted `stage` / `meta` / `token`, all 14 golden turns passed end-to-end
- **Expanded corpus verification** (SQLite + PostgreSQL 16): **27 regulatory sources / 9,377 child vectors**; live `BAGGAGE_666` (`SRO 666(I)/2006`), `IPO_545` (`SRO 545(I)/2022`), `EDS_2335` (`SRO 2335(I)/2025`), and `EFS_957` (`SRO 957(I)/2021`) all returned `GROUNDED` (`STRONG`) with `0` guard violations
- **Docker Compose cold-boot verification** (`docker compose up --build -d` on PostgreSQL 16): applied migrations `001`–`016`, auto-seeded `7,591` tariff lines + `27` regulatory sources + `9,377` vectors, `/health` 200, `/health/database` 200 connected, `/health/customs-audit` `checkpoint_ready: true`, `/app/` 200, demo shipment load 201, coverage 27 docs
- **Render Free Tier slim container verification** (`backend/Dockerfile.render` with `--memory=512m`): built cleanly, booted cleanly against PostgreSQL 16, skipped all 27 sources / 9,377 vectors idempotently in `<1s`, `/health` / `/health/database` / `/health/customs-audit` / `/app/` all 200, steady-state RAM **`167.6 MiB / 512 MiB`**

---

## 2. What Was Broken and What Changed

### Pass 1 — Core RAG, Memory, Guards & Backend Hardening
- `tests/golden_rag_set.json` (`fcefdb4`): Added 14-turn golden evaluation set grounded in actual indexed documents (5 direct, 3 paraphrase, 3 two-turn conversations).
- `backend/app/services/regulatory/chunking.py`, `ingestion.py`, `vector_store.py`, `core/config.py` (`2eb8499`): Added 120-char child overlap, merged orphan tails (<80 chars), replaced PDF private-use bullet glyphs (`\uf000`–`\uf8ff`), bumped `INGESTION_VERSION` to `regulatory-ingest-v2`, and aligned default embedding model to `sentence-transformers/all-MiniLM-L6-v2`.
- `backend/app/services/regulatory/retrieval.py`, `knowledge/retriever.py`, `knowledge/tariff_lookup.py`, `pipeline.py` (`9b872c0`): Rescued exact SRO chunks into reranking, indexed metadata in BM25, raised per-query candidate pool 15→30, anchored multi-query fusion on the real question, resolved `raw cotton` → `52010090`, and prevented tariff lookup from hijacking concession comparisons.
- `backend/app/services/customs_chat/pipeline.py`, `understanding/rewriter.py`, `generation/prompts.py`, `guards/scope_vocab.py`, `memory/history.py`, `api/routes/customs_chat.py`, `frontend/src/pages/CustomsChatPage.tsx` (`6bc6837`): Rewrote follow-ups *before* scope classification, added deterministic offline fallback rewrite, added `efs`/`ioco`/`dirbs`/`pta` scope anchors, broke timestamp ties by role, and persisted `conversationId` per scope in `sessionStorage` with a `"New chat"` button.
- `backend/app/services/customs_chat/pipeline.py`, `guards/claims.py`, `guards/output_guard.py`, `generation/prompts.py`, `core/config.py` (`fe2bf10`): Stopped inferred history HS codes from hijacking deadline questions, passed full citation headers to `output_guard`, matched dotted `S.R.O.` with `SRO`, expanded word-spelled/parenthesized numbers (`sixty (60) days`, `ten per cent`, `180 days`/`6 months`), allowed legalese inside short verbatim quotes, required explicit source citations, and defaulted `customs_chat_enable_verifier` to `False`.
- `backend/app/core/config.py`, `core/database.py`, `api/routes/customs_chat.py`, `schemas/customs_chat.py`, `groq_support.py`, `generation/answerer.py`, `understanding/rewriter.py`, `guards/scope_router.py`, `document_upload_service.py`, `main.py` (`f3ef0f1`): Loaded `backend/.env` regardless of CWD, enabled SQLite `check_same_thread=False`, gave SSE worker threads their own SQLAlchemy `Session`, rejected blank chat messages with HTTP 422, added short per-minute 429 retry + 3rd-tier `qwen/qwen3.8-27b` fallback (600-token OTPM cap), moved sync upload I/O to `asyncio.to_thread`, and added HTTP 503 handler for uncaught DB `OperationalError`/`InterfaceError`.
- `README.md`, `backend/.env.example`, `api/routes/customs_chat.py` (`3d94511`): Synced stale counts/models to match actual code.
- `backend/app/services/customs_chat/knowledge/retriever.py`, `guards/claims.py`, `extraction/ocr_extractor.py`, `tests/unit/test_golden_rag_set.py` (`4a44df6`): Added 6 regression tests covering Stages A–E; fixed bare `"sro"` token matching in `_anchor_content_relevance` and exact-SRO fusion sorting; fixed plural unit expansion `(days?|months?|years?)`; resolved `backend/`-relative `CUSTOMS_OCR_EXECUTABLE` paths.

### Pass 2 — Fixing Every Remaining Broken & Unverified Item
- `backend/app/mcp_server.py`, `groq_support.py`, `knowledge/retriever.py`, `guards/scope_vocab.py` (`6e1fa1e`): Added missing return type annotations in `mcp_server.py` (eliminating the last `mypy` note), updated `BGE-Small` docstring to `MiniLM-L6`, raised short per-minute 429 backoff cap `12.0s → 30.0s`, lowered `_MAX_PROMPT_EXCERPT_CHARS` `2200 → 1600` to ease Groq 8,000 TPM reservations, and added `export development surcharge` & `eds` scope anchors.
- `.gitignore`, `.dockerignore`, `backend/Dockerfile`, `backend/Dockerfile.render`, `sources.py`, `ingestion.py`, `retrieval.py`, `api/routes/customs_chat.py`, `regulatory_data/...` (`28e282b`): Downloaded and SHA-256 verified **Import Policy Order, 2022 (`SRO 545(I)/2022`)**, **Baggage Rules, 2006 (`SRO 666(I)/2006`)**, **Textile Duty Drawback (`SRO 209(I)/2009`)**, and **EDS Exemption (`SRO 2335(I)/2025`)** (+ clean validated text derivative for `SRO 2335(I)/2025`); fixed `ingestion.py` idempotency check to key on `(source_path, source_document)` so multiple page windows of one PDF ingest independently; brought the corpus to **27 sources / 9,377 vectors**; updated `import_policy` retrieval priority and `/coverage` metadata.
- `backend/migrations/016_expand_fts_and_fix_shipment_fk.sql`, `lexical_index.py`, `docker-compose.yml`, `test_render_neon_deployment.py` (`d2f08b8`): Dropped stale PostgreSQL `shipment_id → customs_audit_workflows(id)` foreign keys that disagreed with the ORM models; expanded PostgreSQL `search_vector` to index `source_document`, `sro_number`, `section`, and `text`; stripped stopwords (`or`, question words) from PostgreSQL `tsquery` input; fixed `docker-compose.yml` port `5432` conflict (`${POSTGRES_HOST_PORT:-55432}:5432`), added optional `env_file: ./backend/.env`, overrode container `CUSTOMS_OCR_EXECUTABLE: tesseract`, and stopped blanking `GROQ_API_KEY`.
- `.dockerignore`, `guards/output_guard.py`, `guards/claims.py`, `tests/unit/test_golden_rag_set.py` (`c81697d`): Excluded `backend/.local` (`213 MB`) from Docker build context; fixed `_scope_drift()` false refusals on verbatim evidence terms (`cooking range` in Baggage Rules, `Order of the President` in EFS rules) while still refusing real off-topic drift; expanded word-spelled currency amounts (`five hundred US dollars` → `$500`, `one thousand US dollars` → `USD 1,000`); added regression tests.

---

## 3. Still Broken or UNVERIFIED

Every local code, corpus, test, `mypy` note, and Docker/Render container issue from Pass 1 is fixed and verified. Only external boundaries remain:

- **Remote Render.com cloud redeploy (not triggered)**: `fix/pipeline-hardening` was not merged/pushed to `main` (per safety rule: never modify `main`). Once you merge `fix/pipeline-hardening` into `main` and push, Render will deploy the verified `Dockerfile.render` image (`167.6 MiB / 512 MiB`).
- **Remaining non-indexed data sources** (documented on `GET /api/v1/customs-chat/coverage`):
  - Import Policy Order 2022 middle HS-code Annex tables (pages 31–480; operative clauses 1–22, Appendix-A banned items, and Appendices E–O are indexed)
  - Commodity-specific FBR Valuation Rulings (general Customs Valuation Rules inside Customs Rules 2001 are indexed)
  - Post-2009 amendments to Textile Duty Drawback `SRO 209(I)/2009` (base schedule is indexed as `historical_reference`)
  - Sales tax / income tax SRO exemptions and live NBP daily customs exchange-rate feeds
- **External Groq free-tier quota limits**: `openai/gpt-oss-120b` and `openai/gpt-oss-20b` cap at `100` RPD / `200,000` TPD, and `qwen/qwen3.8-27b` caps at `1,000` OTPM. The 3-tier cascade + shorter excerpts handle normal bursts, not sustained heavy traffic.

---

## 4. Defaults Chosen Where Ambiguous

- **Embedding model default (`sentence-transformers/all-MiniLM-L6-v2`)**: Matches `backend/.env`, local cache, and existing retrieval tests instead of uncached `BAAI/bge-small-en-v1.5`.
- **LLM output verifier default (`CUSTOMS_CHAT_ENABLE_VERIFIER=false`)**: Deterministic `output_guard` checks every number, currency amount, duration, SRO, rule/section, and HS code without doubling Groq calls per turn.
- **3rd-tier Groq fallback (`qwen/qwen3.8-27b`, capped at `600` output tokens)**: Fresh quota pool, supports JSON object mode, stays safely under Groq's `1,000` OTPM ceiling.
- **Frontend chat persistence (`sessionStorage` per scope)**: Preserves `conversationId` across tab refreshes while starting fresh in a new browser session, paired with a `"New chat"` button.
- **Import Policy Order 2022 page windows (`(1, 30)` and `(481, 529)`)**: Indexes all operative rules (clauses 1–22), Appendix-A banned items, and Appendices E–O (including statutory vehicle import rules) while keeping Render Free Tier RAM at `167.6 MiB / 512 MiB`.
- **Docker Compose host PostgreSQL port (`${POSTGRES_HOST_PORT:-55432}:5432`)**: Prevents immediate startup failure on machines already running PostgreSQL on port `5432`.
