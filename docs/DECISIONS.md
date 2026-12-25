# CACE Architectural & Process Decisions

This log records every notable deviation, trade-off, or design decision made during the hardening plan (`docs/FIX_PLAN.md`). Format: **Decision · Alternatives considered · Why**.

---

## D-001 — Handling pre-merged `fix/full-workflow-audit` in Phase 0
- **Date:** 2026-12-26
- **Decision:** Keep the existing fast-forward merge of `fix/full-workflow-audit` (`21a17a9..8956288`) on `main`, tag `21a17a9` as `pre-workflow-audit` for rollback, and execute the remaining Phase 0 work (docs setup + `/api/health` commit endpoint) on `phase/0-ship-finished-work`.
- **Alternatives considered:** Resetting `main` back to `21a17a9` and force-pushing so `fix/full-workflow-audit` could be re-merged via a merge commit.
- **Why:** Rule 7 forbids force-pushing, and `8956288` was already live and verified on Render right before Phase 0 began. Tagging `21a17a9` gives the exact pre-audit rollback point without rewriting shared history.

## D-002 — Adding `GET /api/health` alongside existing `GET /health`
- **Date:** 2026-12-26
- **Decision:** Keep `GET /health` returning the exact legacy payload `{"status": "ok", "message": "API is running"}` and add a separate `GET /api/health` endpoint returning `{"status": "ok", "message": "API is running", "commit": "<sha>"}` (reading `RENDER_GIT_COMMIT`, falling back to `GIT_COMMIT`, then `"unknown"`).
- **Alternatives considered:** Adding `"commit"` directly to `GET /health`.
- **Why:** Existing contract test `backend/tests/unit/test_health.py::test_health_check` asserts exact equality on `GET /health`, and `render.yaml` points `healthCheckPath` at `/health`. Adding `GET /api/health` preserves backward compatibility and prepares for Phase 1's `/api/health` + `/api/ready` split without weakening any existing test (Rule 2).

## D-003 — Merging Phase 0 without `gh pr create`
- **Date:** 2026-12-26
- **Decision:** Push `phase/0-ship-finished-work` to `origin`, run all CI gates locally, and merge into `main` with `git merge --no-ff` (preserving a real merge commit for `git revert -m 1 <merge-sha>`).
- **Alternatives considered:** Stopping to install and authenticate the GitHub CLI (`gh`) before finishing Phase 0.
- **Why:** `gh` is not installed in this environment, and Phase 0 is pre-approved in `docs/FIX_PLAN.md` (Rule 9). Using `--no-ff` preserves branch history and clean single-commit rollback. Install `gh` before Phase 1+ PRs if GitHub PR reviews are desired.

## D-004 — Resume-Ready Fast Track Scope (`chore/resume-polish`)
- **Date:** 2026-12-26
- **Decision:** Because CACE is a personal portfolio/resume project (not a multi-tenant commercial product), prioritize a small high-impact polish pass: (1) reject `.docx` with `415` at upload time for extraction parity, (2) normalize Unicode narrow spaces (`\u202f`) and force comparison questions through the query rewriter, (3) show friendly expired-PDF guidance after Render restarts, and (4) polish `README.md` with live demo URLs and honest scope notes. Deliberately park Phases 1, 3, 4, 5, 7, and 8 for now.
- **Alternatives considered:** Executing all 9 phases of `docs/FIX_PLAN.md` (Alembic, Neon Object Storage/S3, Argon2id+JWT+CSRF multi-tenant auth, Postgres `SKIP LOCKED` job queue, Playwright E2E, and 450-page IPO annex parser).
- **Why:** A login wall slows down recruiters trying a portfolio link, and heavy enterprise plumbing adds maintenance surface without proportional interview ROI compared to keeping the existing RAG/LangGraph/FastAPI/Decimal architecture crisp, open, and thoroughly verified.
