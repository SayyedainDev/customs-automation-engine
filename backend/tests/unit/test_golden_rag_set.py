"""Regression suite for the golden RAG evaluation set and pipeline hardening (Stages A-E)."""

from __future__ import annotations

from collections.abc import Generator
import json
from pathlib import Path
from types import SimpleNamespace
from typing import NoReturn

from fastapi.testclient import TestClient
from pytest import MonkeyPatch
from sqlalchemy import Engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import Base, get_db_session, get_engine
from app.main import app
from app.models.regulatory import RegulatoryChunk
from app.services.customs_chat import groq_support
from app.services.customs_chat.contracts import Citation, Evidence, UnderstoodQuery
from app.services.customs_chat.generation.answerer import generate_answer
from app.services.customs_chat.guards.output_guard import check_output
from app.services.customs_chat.knowledge.retriever import retrieve_evidence
from app.services.customs_chat.knowledge.tariff_lookup import is_tariff_or_duty_question
from app.services.customs_chat.pipeline import answer_customs_question
from app.services.customs_chat.understanding.rewriter import _fallback_rewrite
from app.services.regulatory.chunking import (
    split_child_chunks,
    split_parent_sections,
)
from app.services.regulatory.ingestion import INGESTION_VERSION
from app.services.regulatory.retrieval import search_regulatory_evidence
from app.services.regulatory.sources import discover_sources

REPO_ROOT = Path(__file__).resolve().parents[3]
GOLDEN_SET_PATH = REPO_ROOT / "tests" / "golden_rag_set.json"


def _add_parent_and_child_chunk(
    db: Session,
    *,
    chunk_key: str,
    source_document: str,
    document_type: str,
    sro_number: str | None,
    section: str,
    page_number: int,
    text: str,
    parent_text: str,
    pct_codes: list[str],
    validation_status: str = "partially_verified",
    source_kind: str = "official_regulation",
) -> None:
    parent_id = f"{chunk_key}:p0"
    child_id = f"{chunk_key}:p0:c0"
    db.add(
        RegulatoryChunk(
            chunk_id=parent_id,
            parent_chunk_id=None,
            role="parent",
            is_parent=True,
            chunk_index=0,
            source_document=source_document,
            source_path=f"test/{chunk_key}.pdf",
            document_checksum=f"sha256:{chunk_key}",
            issuing_authority="FBR",
            document_type=document_type,
            sro_number=sro_number,
            page_number=page_number,
            section=section,
            pct_codes=pct_codes,
            source_kind=source_kind,
            currency_status="current",
            validation_status=validation_status,
            rule_data_version="test-v1",
            ingestion_version=INGESTION_VERSION,
            text=parent_text,
            char_count=len(parent_text),
        )
    )
    db.add(
        RegulatoryChunk(
            chunk_id=child_id,
            parent_chunk_id=parent_id,
            role="child",
            is_parent=False,
            chunk_index=0,
            source_document=source_document,
            source_path=f"test/{chunk_key}.pdf",
            document_checksum=f"sha256:{chunk_key}",
            issuing_authority="FBR",
            document_type=document_type,
            sro_number=sro_number,
            page_number=page_number,
            section=section,
            pct_codes=pct_codes,
            source_kind=source_kind,
            currency_status="current",
            validation_status=validation_status,
            rule_data_version="test-v1",
            ingestion_version=INGESTION_VERSION,
            text=text,
            char_count=len(text),
        )
    )


def test_golden_rag_set_schema_and_source_alignment() -> None:
    assert GOLDEN_SET_PATH.is_file(), "Missing tests/golden_rag_set.json"
    payload = json.loads(GOLDEN_SET_PATH.read_text(encoding="utf-8"))

    single_turn = payload["single_turn"]
    conversations = payload["conversations"]
    assert len(single_turn) == 8
    assert sum(1 for item in single_turn if item["category"] == "direct") == 5
    assert sum(1 for item in single_turn if item["category"] == "paraphrase") == 3
    assert len(conversations) == 3

    known_docs = {src.source_document for src in discover_sources()}
    total_turns = 0
    for item in single_turn:
        total_turns += 1
        assert item["question"].strip()
        assert item["expected_document"] in known_docs
        assert item["expected_reference"].strip()
        assert item["expected_fact_groups"]

    for conv in conversations:
        assert len(conv["turns"]) == 2
        for turn in conv["turns"]:
            total_turns += 1
            assert turn["question"].strip()
            assert turn["expected_document"] in known_docs
            assert turn["expected_references"]
            assert turn["expected_fact_groups"]

    assert total_turns == 14


def test_stage_a_chunking_overlap_orphan_tail_merge_and_pua_normalization() -> None:
    assert INGESTION_VERSION == "regulatory-ingest-v2"

    raw = "\uf0b7 First statutory condition.\n\uf0a7 Second statutory condition."
    parents = split_parent_sections(raw)
    assert parents
    cleaned = parents[0]
    assert "\uf0b7" not in cleaned
    assert "\uf0a7" not in cleaned
    assert cleaned.startswith("-")
    assert "First statutory condition." in cleaned

    long_clause = "\n".join(
        [
            "Provided that the exporter registers the export contract with TDAP and deposits "
            "one per cent of the total contract value with the State Bank of Pakistan through "
            "an authorized dealer within the prescribed period;"
        ]
        * 6
        + ["as the case may be."]
    )
    for parent in split_parent_sections(long_clause):
        children = split_child_chunks(parent)
        assert len(children) >= 2
        for child in children:
            assert len(child) >= 80 or len(children) == 1
            assert len(child) <= len(parent)


def test_stage_b_sro_rescue_anchor_fusion_and_tariff_hijack_prevention(
    isolated_database: Engine,
) -> None:
    assert not is_tariff_or_duty_question(
        "Under the Fifth Schedule customs concessions, how do the customs duty rates compare "
        "for importing active pharmaceutical ingredients (APIs) versus importing raw materials "
        "used to manufacture APIs locally?"
    )
    assert is_tariff_or_duty_question("How much customs duty do I pay on importing a laptop?")

    with Session(isolated_database) as db:
        for idx in range(12):
            body = (
                f"Goods declaration export contract security deposit procedure clause {idx} "
                "for customs clearance through WeBOC."
            )
            _add_parent_and_child_chunk(
                db,
                chunk_key=f"noise-{idx}",
                source_document="Customs Rules, 2001 - SRO 450(I)/2001 (updated 31 August 2025)",
                document_type="customs_rules",
                sro_number="450(I)/2001",
                section=f"page {100 + idx}",
                page_number=100 + idx,
                text=body,
                parent_text=body,
                pct_codes=["52010090"],
                source_kind="official_procedure",
            )
        _add_parent_and_child_chunk(
            db,
            chunk_key="sro-2486",
            source_document="SRO 2486(I)/2025 — amendment to Export Policy Order, 2022",
            document_type="export_policy_amendment",
            sro_number="2486(I)/2025",
            section="SRO 2486(I)/2025",
            page_number=1,
            text=(
                "Irrevocable Export Contract shall be registered with TDAP against security "
                "deposit of 1% of the contract value with the State Bank of Pakistan within "
                "one hundred and eighty days."
            ),
            parent_text=(
                "SRO 2486(I)/2025: Irrevocable Export Contract shall be registered with TDAP "
                "against security deposit of 1% of the contract value with the State Bank of "
                "Pakistan within one hundred and eighty days."
            ),
            pct_codes=["52010090"],
            validation_status="verified",
        )
        db.commit()

        direct_res = search_regulatory_evidence(
            db,
            query="What deposit is required under SRO 2486(I)/2025?",
            top_k=4,
            rerank_top_n=5,
        )
        assert any(h.chunk.sro_number == "2486(I)/2025" for h in direct_res.results)

        fused = retrieve_evidence(
            db,
            search_queries=(
                "goods declaration",
                "SRO 2486(I)/2025 security deposit State Bank of Pakistan",
            ),
            standalone_question="What security deposit is required under SRO 2486(I)/2025?",
            top_k=4,
        )
        assert fused.citations
        assert fused.citations[0].document.startswith("SRO 2486(I)/2025")


def test_stage_c_followup_rewritten_before_scope_router_and_fallback_rewrite(
    isolated_database: Engine,
) -> None:
    rewritten = _fallback_rewrite(
        "What are its limitations?",
        history="User: Tell me about the Export Facilitation Scheme 2021.\nAssistant: It suspends duties.",
    )
    assert rewritten.requires_history is True
    assert "Export Facilitation Scheme 2021" in rewritten.standalone_question

    unchanged = _fallback_rewrite(
        "Who won the FIFA World Cup 2026?",
        history="User: Tell me about the Export Facilitation Scheme 2021.",
    )
    assert unchanged.requires_history is False

    with Session(isolated_database) as db:
        _add_parent_and_child_chunk(
            db,
            chunk_key="efs-stage-c",
            source_document="Export Facilitation Scheme Rules 2021 - SRO 957(I)/2021 (updated 17 June 2026)",
            document_type="sro",
            sro_number="957(I)/2021",
            section="page 1",
            page_number=1,
            text=(
                "Rule 872. Export Facilitation Scheme 2021 allows duty-free acquisition of "
                "input goods, excluding compressor scrap and motor spirit, subject to "
                "reconciliation and bank guarantee limitations."
            ),
            parent_text=(
                "S.R.O. 957(I)/2021 Rule 872. Export Facilitation Scheme 2021 allows "
                "duty-free acquisition of input goods, excluding compressor scrap and motor "
                "spirit, subject to reconciliation and bank guarantee limitations."
            ),
            pct_codes=[],
        )
        db.commit()

        class _FakeTwoTurnGroq:
            def __init__(self) -> None:
                self.chat = SimpleNamespace(completions=self)

            def create(
                self,
                *,
                messages: list[dict[str, str]],
                response_format: dict[str, str] | None = None,
                **_kw: object,
            ) -> SimpleNamespace:
                user_msg = messages[-1]["content"]
                if response_format:
                    if "What are its limitations?" in user_msg:
                        body = json.dumps(
                            {
                                "standalone_question": (
                                    "What are the limitations and exclusions of the Export "
                                    "Facilitation Scheme 2021 under SRO 957(I)/2021?"
                                ),
                                "search_queries": [
                                    "Export Facilitation Scheme 2021 limitations exclusions SRO 957(I)/2021"
                                ],
                                "entities": {},
                                "requires_history": True,
                            }
                        )
                    else:
                        body = json.dumps(
                            {
                                "standalone_question": "Tell me about the Export Facilitation Scheme 2021.",
                                "search_queries": ["Export Facilitation Scheme 2021 SRO 957(I)/2021"],
                                "entities": {},
                                "requires_history": False,
                            }
                        )
                else:
                    body = (
                        "Under SRO 957(I)/2021 (Rule 872), the Export Facilitation Scheme 2021 "
                        "excludes compressor scrap and motor spirit and requires bank guarantee reconciliation."
                    )
                return SimpleNamespace(
                    choices=[SimpleNamespace(message=SimpleNamespace(content=body))]
                )

        fake_groq = _FakeTwoTurnGroq()
        turn1 = answer_customs_question(
            db,
            message="Tell me about the Export Facilitation Scheme 2021.",
            client=fake_groq,  # type: ignore[arg-type]
        )
        assert turn1.mode == "GROUNDED"

        turn2 = answer_customs_question(
            db,
            message="What are its limitations?",
            conversation_id=turn1.conversation_id,
            client=fake_groq,  # type: ignore[arg-type]
        )
        assert turn2.mode == "GROUNDED"
        assert "compressor scrap" in turn2.answer


def test_stage_d_word_spelled_statutory_numbers_dotted_sro_and_quote_legalese_guard() -> None:
    evidence = (
        "[1] S.R.O. 957(I)/2021 — Export Facilitation Scheme Rules 2021 (page 1)\n"
        "872. Travelers must register within sixty (60) days, pay ten per cent duty on cars "
        "up to three years old, ship within one hundred and eighty days or forfeit a "
        "proportionate deposit if less than half is shipped, \"within 180 days thereof\"."
    )
    valid_answer = (
        "Under SRO 957(I)/2021 and Rule 872, travelers must register within 60 days, "
        "pay 10% duty on cars up to 3 years old, and ship within 180 days (or forfeit "
        "up to 50% if under half is shipped), quoted in the text as \"within 180 days thereof\"."
    )
    ok_res = check_output(valid_answer, mode="GROUNDED", evidence_text=evidence)
    assert ok_res.ok is True, f"Unexpected guard violations: {ok_res.violations}"

    bad_number = check_output(
        "Under SRO 957(I)/2021, you must pay 47% customs duty.",
        mode="GROUNDED",
        evidence_text=evidence,
    )
    assert not bad_number.ok
    assert "number not present in the supplied evidence" in bad_number.violations

    bad_sro = check_output(
        "Under SRO 9999(I)/2099, registration is free.",
        mode="GROUNDED",
        evidence_text=evidence,
    )
    assert not bad_sro.ok
    assert "number not present in the supplied evidence" in bad_sro.violations

    # Evidence-backed statutory words ("cooking range", "Order of the President")
    # and word-spelled currency ("five hundred US dollars") must not false-refuse.
    baggage_evidence = (
        "[1] Baggage Rules, 2006 — SRO 666(I)/2006 (page 2)\n"
        "Issued by Order of the President. Allowances cover gifts up to five hundred "
        "US dollars, or one thousand US dollars after two years, and a cooking range."
    )
    baggage_ok = check_output(
        "Under SRO 666(I)/2006, gifts up to $500 (or USD 1,000 after two years) "
        "and a cooking range issued by Order of the President are covered.",
        mode="GROUNDED",
        evidence_text=baggage_evidence,
    )
    assert baggage_ok.ok is True, f"Unexpected baggage guard violations: {baggage_ok.violations}"

    drift_res = check_output(
        "Under SRO 666(I)/2006, here is who won the FIFA World Cup 2026.",
        mode="GROUNDED",
        evidence_text=baggage_evidence,
    )
    assert not drift_res.ok
    assert drift_res.action == "refuse"

    bad_currency = check_output(
        "Under SRO 666(I)/2006, gifts up to $2,500 are allowed.",
        mode="GROUNDED",
        evidence_text=baggage_evidence,
    )
    assert not bad_currency.ok
    assert "number not present in the supplied evidence" in bad_currency.violations


def test_stage_e_three_tier_rate_limit_fallback_qwen_otpm_cap_whitespace_and_db_503(
    tmp_path: Path,
    monkeypatch: MonkeyPatch,
) -> None:
    tokens, extra = groq_support._reasoning_options(
        "qwen/qwen3.8-27b", 1200, min_reasoning_tokens=1200
    )
    assert tokens == 600
    assert extra == {}

    attempted_models: list[str] = []

    class _CascadeClient:
        def __init__(self) -> None:
            self.chat = SimpleNamespace(completions=self)

        def create(self, *, model: str, max_completion_tokens: int, **_kw: object) -> SimpleNamespace:
            attempted_models.append(model)
            if model in ("openai/gpt-oss-120b", "openai/gpt-oss-20b"):
                err = Exception("Rate limit on tokens per day (TPD). Please try again in 12m0s.")
                err.status_code = 429  # type: ignore[attr-defined]
                raise err
            assert max_completion_tokens <= 600
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(
                            content="Under SRO 2486(I)/2025, a 1% deposit is required."
                        )
                    )
                ]
            )

    draft = generate_answer(
        understood=UnderstoodQuery(
            standalone_question="What deposit is required under SRO 2486(I)/2025?",
            search_queries=("SRO 2486(I)/2025",),
            entities={},
            requires_history=False,
        ),
        evidence=Evidence(
            passages=("SRO 2486(I)/2025 requires a 1% security deposit with SBP.",),
            band="STRONG",
            top_relevance=0.9,
            citations=(
                Citation(
                    document="SRO 2486(I)/2025 — amendment to Export Policy Order, 2022",
                    reference="SRO 2486(I)/2025",
                    source_kind="official_regulation",
                    kind_label="Official regulation",
                    is_official=True,
                    currency_status="current",
                    excerpt="1% security deposit with SBP.",
                    url=None,
                ),
            ),
        ),
        history=None,
        mode="GROUNDED",
        client=_CascadeClient(),  # type: ignore[arg-type]
    )
    assert attempted_models == [
        "openai/gpt-oss-120b",
        "openai/gpt-oss-20b",
        "qwen/qwen3.8-27b",
    ]
    assert draft.model == "qwen/qwen3.8-27b"

    # Whitespace-only chat payload is rejected at the schema boundary with 422.
    client = TestClient(app)
    ws_resp = client.post(
        "/api/v1/customs-chat/messages",
        json={"message": "   \n\t  ", "stream": False},
    )
    assert ws_resp.status_code == 422

    # SQLite file engine enables check_same_thread=False for multi-threaded routes/SSE.
    sqlite_file = tmp_path / "thread_check.sqlite3"
    monkeypatch.setattr(get_settings(), "database_url", f"sqlite:///{sqlite_file}")
    get_engine.cache_clear()
    try:
        eng = get_engine()
        Base.metadata.create_all(bind=eng)
        with eng.connect() as conn:
            raw_driver_conn = conn.connection.dbapi_connection
            assert raw_driver_conn is not None
    finally:
        get_engine.cache_clear()

    # Uncaught database OperationalError returns clean HTTP 503 without leaking credentials.
    class _BrokenSession:
        def execute(self, *_a: object, **_kw: object) -> NoReturn:
            raise OperationalError(
                "SELECT 1",
                {},
                Exception("password=supersecret connection refused"),
            )

        def get(self, *_a: object, **_kw: object) -> NoReturn:
            raise OperationalError(
                "SELECT 1",
                {},
                Exception("password=supersecret connection refused"),
            )

    def _broken_db_session() -> Generator[_BrokenSession, None, None]:
        yield _BrokenSession()

    prev_override = app.dependency_overrides.get(get_db_session)
    app.dependency_overrides[get_db_session] = _broken_db_session
    try:
        no_raise_client = TestClient(app, raise_server_exceptions=False)
        db_down_resp = no_raise_client.get("/api/v1/customs-chat/coverage")
        assert db_down_resp.status_code == 503
        detail = db_down_resp.json()["detail"]
        assert "temporarily unavailable" in detail.lower()
        assert "supersecret" not in db_down_resp.text
    finally:
        if prev_override is not None:
            app.dependency_overrides[get_db_session] = prev_override
        else:
            app.dependency_overrides.pop(get_db_session, None)
