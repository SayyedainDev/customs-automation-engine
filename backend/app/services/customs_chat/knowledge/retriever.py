"""Adapter over the existing hybrid RAG for the customs_chat pipeline.

docs/CUSTOMS_CHATBOT_ARCHITECTURE.md sections 7.1-7.3. Reuses
``search_regulatory_evidence`` unchanged in every stage except one: it is
called with ``min_relevance=0.0`` so the hard ``evidence_not_found`` cutoff
never fires here - every candidate the reranker ordered comes back, each
carrying its true ``lexical_relevance_score``, and this module bands them
into STRONG/WEAK/NONE (``knowledge/banding.py``) instead of getting a single
accept/reject bit. Multiple query variants (from ``understanding/rewriter``)
are each searched and fused by taking, per parent chunk, the best relevance
seen across variants - simple max-fusion rather than a second RRF pass,
which is enough to get the benefit of query expansion without duplicating
the fusion logic retrieval.py already does internally per-query.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.services.assistant.product_resolver import resolve_product
from app.services.customs_chat.contracts import Citation, Evidence
from app.services.customs_chat.knowledge.banding import band_for_relevance
from app.services.regulatory.retrieval import ScoredEvidence, search_regulatory_evidence, tokenize
from app.services.regulatory.source_kinds import (
    is_official,
    referenced_official_source,
    resolve_source_kind,
    source_kind_label,
)

#: Passed to search_regulatory_evidence so the hard evidence_not_found gate
#: never fires here - see the module docstring.
_NO_GATE = 0.0
#: How many reranked candidates each query variant contributes before fusion.
_CANDIDATES_PER_QUERY = 30
#: Per-passage prompt budget so 6 citations stay well inside Groq Free Tier TPM.
_MAX_PROMPT_EXCERPT_CHARS = 1600
_VARIANT_RRF_K = 20

_QUESTION_STOPWORDS = frozenset(
    {
        "a", "about", "an", "and", "any", "are", "as", "at", "be", "been",
        "both", "bring", "by", "can", "compare", "could", "did", "do", "does",
        "for", "from", "get", "give", "happen", "happens", "has", "have",
        "how", "i", "if", "in", "into", "is", "it", "its", "live", "many",
        "may", "me", "might", "much", "must", "my", "need", "no", "not", "of",
        "on", "only", "or", "our", "should", "so", "some", "such", "tell",
        "than", "that", "the", "their", "them", "then", "there", "these",
        "they", "this", "those", "to", "under", "us", "versus", "vs", "want",
        "was", "we", "were", "what", "when", "where", "which", "who", "whom",
        "why", "will", "with", "within", "without", "would", "you", "your",
    }
)


@dataclass
class _Fused:
    evidence: ScoredEvidence
    key: str
    anchor_relevance: float = 0.0
    fusion_score: float = 0.0
    from_anchor_query: bool = False
    exact_sro_match: bool = False


def _doc_tokens_for_evidence(evidence: ScoredEvidence) -> set[str]:
    chunk = evidence.chunk
    parent = evidence.parent
    searchable = " ".join(
        part
        for part in (
            parent.text if parent and parent.text else chunk.text,
            chunk.source_document,
            chunk.document_type,
            chunk.sro_number,
            chunk.section,
        )
        if part
    )
    return set(tokenize(searchable))


_TOC_HEADER_RE = re.compile(
    r"\b(?:table\s+of\s+contents|contents)\b|\bindex\b.{0,120}\bpage\s+no\b",
    re.IGNORECASE | re.DOTALL,
)


def _is_toc_like(evidence: ScoredEvidence) -> bool:
    """Detect Table-of-Contents / Index pages so real regulatory body pages rank above them."""
    text = (evidence.parent.text if evidence.parent and evidence.parent.text else evidence.chunk.text) or ""
    if len(text) > 1200:
        return False
    if _TOC_HEADER_RE.search(text):
        return True
    return "sr. no." in text.casefold() and "description" in text.casefold() and "page" in text.casefold()


def _stem_token(tok: str) -> str:
    if len(tok) >= 4 and tok.endswith("s") and not tok.endswith("ss"):
        return tok[:-1]
    return tok


def _anchor_content_relevance(anchor_tokens: set[str], evidence: ScoredEvidence) -> float:
    """Measure overlap against the user's substantive question terms so a
    generic 2-word rewritten sub-query ('goods declaration') cannot outrank
    passages matching the full question."""
    if not anchor_tokens:
        return evidence.lexical_relevance_score
    doc_tokens = _doc_tokens_for_evidence(evidence)
    doc_stems = {_stem_token(t) for t in doc_tokens}
    hits = sum(
        1 for t in anchor_tokens if t in doc_tokens or _stem_token(t) in doc_stems
    )
    overlap = hits / len(anchor_tokens)
    sro_bonus = (
        0.35
        if any(t.startswith("sro") and len(t) > 3 and t in doc_tokens for t in anchor_tokens)
        else 0.0
    )
    pct_bonus = (
        0.35
        if any(t.startswith("pct") and len(t) > 3 and t in doc_tokens for t in anchor_tokens)
        else 0.0
    )
    return overlap + sro_bonus + pct_bonus


def _reference(chunk) -> str | None:  # type: ignore[no-untyped-def]
    if chunk.section:
        return chunk.section
    if chunk.page_number:
        return f"page {chunk.page_number}"
    return None


def _to_citation(evidence: ScoredEvidence) -> Citation:
    chunk = evidence.chunk
    parent = evidence.parent
    kind = resolve_source_kind(chunk)
    excerpt_text = parent.text if parent and parent.text else chunk.text
    return Citation(
        document=chunk.source_document,
        reference=_reference(chunk),
        source_kind=kind,
        kind_label=source_kind_label(kind),
        is_official=is_official(kind),
        currency_status=chunk.currency_status,
        excerpt=excerpt_text,
        url=chunk.source_url or referenced_official_source(chunk, kind),
    )


def format_citation_for_prompt(citation: Citation, index: int) -> str:
    """``[1] document — reference (kind, currency)\\npassage`` - the shape
    ``generation.prompts.build_answer_user_prompt`` expects. Kept separate
    from the model prompt text itself so a display-only citation change
    never touches prompt wording."""
    header_bits = [citation.document]
    if citation.reference:
        header_bits.append(citation.reference)
    header = " — ".join(header_bits)
    tags = citation.kind_label
    if citation.currency_status and citation.currency_status != "current":
        tags += f", {citation.currency_status}"
    excerpt = citation.excerpt.strip()[:_MAX_PROMPT_EXCERPT_CHARS]
    return f"[{index}] {header} ({tags})\n{excerpt}"


def retrieve_evidence(
    db: Session,
    *,
    search_queries: tuple[str, ...],
    standalone_question: str | None = None,
    pct_code: str | None = None,
    destination_country: str | None = None,
    top_k: int | None = None,
    tau_high: float | None = None,
    tau_low: float | None = None,
) -> Evidence:
    settings = get_settings()
    resolved_top_k = top_k or settings.customs_chat_top_k
    resolved_tau_high = tau_high if tau_high is not None else settings.customs_chat_tau_high
    resolved_tau_low = tau_low if tau_low is not None else settings.customs_chat_tau_low

    ordered_queries: list[str] = []
    seen_q: set[str] = set()
    for candidate_q in (standalone_question, *(search_queries or ())):
        cleaned_q = (candidate_q or "").strip()
        if cleaned_q and cleaned_q.casefold() not in seen_q:
            seen_q.add(cleaned_q.casefold())
            ordered_queries.append(cleaned_q)

    if not ordered_queries:
        return Evidence(passages=(), band="NONE", top_relevance=0.0, citations=(), degraded_mode=False)

    anchor_query = ordered_queries[0]
    raw_anchor_tokens = set(tokenize(anchor_query))
    anchor_content_tokens = {t for t in raw_anchor_tokens if t not in _QUESTION_STOPWORDS} or raw_anchor_tokens
    anchor_sro_tokens = {
        t for t in anchor_content_tokens if t.startswith("sro") and len(t) > 3
    }

    resolved_pct = pct_code
    if not resolved_pct:
        product_res = resolve_product(anchor_query)
        if product_res is not None and product_res.is_resolved and product_res.pct_code:
            resolved_pct = product_res.pct_code

    fused: dict[str, _Fused] = {}
    degraded = False
    pct_scopes: tuple[str | None, ...] = (resolved_pct, None) if resolved_pct else (None,)
    for q_idx, query in enumerate(ordered_queries):
        is_anchor = q_idx == 0
        query_weight = 1.35 if is_anchor else 1.0
        for active_pct in pct_scopes:
            scope_weight = 1.15 if active_pct is not None else 1.0
            output = search_regulatory_evidence(
                db,
                query=query,
                pct_code=active_pct,
                destination_country=destination_country,
                top_k=max(resolved_top_k * 4, 24),
                rerank_top_n=max(_CANDIDATES_PER_QUERY, 40),
                min_relevance=_NO_GATE,
            )
            degraded = degraded or output.degraded_mode
            for rank_idx, item in enumerate(output.results, start=1):
                key = item.parent.chunk_id
                rrf_contrib = (query_weight * scope_weight) / (_VARIANT_RRF_K + rank_idx)
                anchor_rel = _anchor_content_relevance(anchor_content_tokens, item)
                effective_rel = max(
                    anchor_rel,
                    item.lexical_relevance_score
                    if is_anchor
                    else min(item.lexical_relevance_score, anchor_rel + 0.30),
                )
                if active_pct is not None and item.chunk.pct_codes and active_pct in item.chunk.pct_codes:
                    if anchor_rel >= resolved_tau_low:
                        effective_rel = max(effective_rel, anchor_rel + 0.35)
                updated_item = ScoredEvidence(
                    chunk=item.chunk,
                    parent=item.parent,
                    bm25_score=item.bm25_score,
                    bm25_rank=item.bm25_rank,
                    dense_score=item.dense_score,
                    dense_rank=item.dense_rank,
                    rrf_score=item.rrf_score,
                    rrf_rank=item.rrf_rank,
                    cross_encoder_score=item.cross_encoder_score,
                    cross_encoder_rank=item.cross_encoder_rank,
                    lexical_relevance_score=round(effective_rel, 6),
                )
                sro_hit = bool(
                    anchor_sro_tokens
                    and (anchor_sro_tokens & _doc_tokens_for_evidence(item))
                )
                existing = fused.get(key)
                if existing is None:
                    fused[key] = _Fused(
                        evidence=updated_item,
                        key=key,
                        anchor_relevance=anchor_rel,
                        fusion_score=rrf_contrib,
                        from_anchor_query=is_anchor,
                        exact_sro_match=sro_hit,
                    )
                else:
                    existing.fusion_score += rrf_contrib
                    existing.anchor_relevance = max(existing.anchor_relevance, anchor_rel)
                    existing.exact_sro_match = existing.exact_sro_match or sro_hit
                    if is_anchor and not existing.from_anchor_query:
                        existing.evidence = updated_item
                        existing.from_anchor_query = True
                    elif updated_item.lexical_relevance_score > existing.evidence.lexical_relevance_score:
                        existing.evidence = updated_item

    ordered = sorted(
        fused.values(),
        key=lambda f: (
            1 if f.evidence.lexical_relevance_score >= resolved_tau_low else 0,
            1 if f.exact_sro_match else 0,
            0 if _is_toc_like(f.evidence) else 1,
            round(f.fusion_score + 0.03 * f.anchor_relevance, 4),
            f.evidence.lexical_relevance_score,
            f.evidence.cross_encoder_score,
        ),
        reverse=True,
    )[:resolved_top_k]

    if not ordered:
        return Evidence(passages=(), band="NONE", top_relevance=0.0, citations=(), degraded_mode=degraded)

    top_relevance = max(f.evidence.lexical_relevance_score for f in ordered)
    band = band_for_relevance(top_relevance, tau_high=resolved_tau_high, tau_low=resolved_tau_low)

    if band == "NONE":
        return Evidence(passages=(), band="NONE", top_relevance=top_relevance, citations=(), degraded_mode=degraded)

    relevant = [
        f for f in ordered if f.evidence.lexical_relevance_score >= resolved_tau_low
    ] or ordered[:1]

    citations = tuple(_to_citation(f.evidence) for f in relevant)
    passages = tuple(c.excerpt for c in citations)
    return Evidence(
        passages=passages,
        band=band,
        top_relevance=top_relevance,
        citations=citations,
        degraded_mode=degraded,
    )
