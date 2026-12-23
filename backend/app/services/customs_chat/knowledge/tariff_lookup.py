"""Exact/prefix HS-code lookup against ``tariff_lines`` - never RAG.

docs/CUSTOMS_CHATBOT_ARCHITECTURE.md section 7.5. A duty-rate question is
answered by looking up a row, not by retrieving and summarising a passage:
table structure a chunk-and-retrieve pipeline destroys is exactly the
structure that carries the meaning here.
"""

from __future__ import annotations

import re

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models.tariff import TariffLine
from app.services.compliance.duty_calculator import calculate_cascading_customs_taxes
from app.services.customs_chat.contracts import TariffLookupResult

_EIGHT_DIGIT = re.compile(r"^\d{8}$")
_PCT_SHAPED = re.compile(r"\b(\d{4})[.\s-]?(\d{4})\b")
_DUTY_QUESTION_RE = re.compile(
    r"\b(duty|duties|tariff|hs\s*code|pct\s*code|customs\s*rate|"
    r"how\s+much\s+(?:duty|tax)|tax(?:es)?\s+on\s+import)\b",
    re.IGNORECASE,
)

#: How many candidates to surface when only a chapter/heading prefix (4 or 6
#: digits) is given - enough to let the user narrow down, not a data dump.
_MAX_PREFIX_CANDIDATES = 8

_PRODUCT_STOPWORDS = frozenset(
    {
        "how",
        "much",
        "duty",
        "duties",
        "do",
        "i",
        "pay",
        "on",
        "importing",
        "import",
        "imported",
        "exporting",
        "export",
        "exported",
        "pakistan",
        "pakistani",
        "customs",
        "tax",
        "taxes",
        "rate",
        "rates",
        "for",
        "a",
        "an",
        "the",
        "what",
        "is",
        "are",
        "of",
        "to",
        "in",
        "into",
        "from",
        "bringing",
        "bring",
        "my",
        "own",
        "new",
        "used",
        "hs",
        "pct",
        "code",
        "codes",
        "tariff",
        "will",
        "be",
        "about",
        "cost",
        "price",
        "charged",
        "charge",
        "applicable",
        "personal",
        "commercial",
        "one",
        "single",
        "item",
        "items",
        "goods",
        "product",
        "products",
        "many",
        "need",
        "check",
        "tell",
        "me",
        "please",
        "file",
        "filing",
        "submit",
        "procedure",
        "register",
        "unregistered",
        "requirements",
        "documents",
        "document",
        "allowed",
        "rule",
        "rules",
        "process",
        "step",
        "steps",
        "under",
        "scheme",
        "residence",
        "transfer",
        "gift",
        "baggage",
        "declaration",
        "psw",
        "dirbs",
        "sro",
        "custom",
    }
)

_PHRASE_SYNONYMS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bsmart\s*phones?\b|\bmobile\s+phones?\b|\bcell\s+phones?\b", re.I), "cellular mobile phone"),
    (re.compile(r"\bsolar\s+panels?\b", re.I), "photovoltaic"),
    (re.compile(r"\bcars?\b", re.I), "motor car"),
)


_POLICY_OR_CONCESSION_RE = re.compile(
    r"\b(concession|exemption|temporary\s+registration|compared\s+to|versus|\bvs\.?\b)\b",
    re.IGNORECASE,
)


def is_tariff_or_duty_question(text: str, *, scope_intent: str | None = None) -> bool:
    """True when the question asks for a product's duty rate, tax, or HS code."""
    if _POLICY_OR_CONCESSION_RE.search(text or "") and not extract_hs_code(text or ""):
        return False
    return scope_intent == "tariff_lookup" or bool(_DUTY_QUESTION_RE.search(text or ""))


def _whole_word_token_matches(token: str, text: str) -> bool:
    return bool(re.search(rf"\b{re.escape(token)}(?:e?s)?\b", text, re.IGNORECASE))


def _normalize_product_tokens(raw: str) -> list[str]:
    text = raw or ""
    for pattern, replacement in _PHRASE_SYNONYMS:
        text = pattern.sub(replacement, text)
    words = re.findall(r"[a-z0-9]+", text.lower())
    normalized: list[str] = []
    seen: set[str] = set()
    for word in words:
        if word in _PRODUCT_STOPWORDS or len(word) < 3 or word.isdigit():
            continue
        token = word
        if len(token) >= 5 and token.endswith("ies"):
            token = token[:-3] + "y"
        elif len(token) >= 5 and token.endswith(("ches", "shes", "sses", "xes", "zes")):
            token = token[:-2]
        elif len(token) >= 4 and token.endswith("s") and not token.endswith("ss"):
            token = token[:-1]
        if token in _PRODUCT_STOPWORDS or len(token) < 3 or token in seen:
            continue
        seen.add(token)
        normalized.append(token)
    return normalized[:4]


def _product_rank_key(
    row: TariffLine,
    tokens: list[str],
) -> tuple[int, int, int, int, int, int, str]:
    clean_desc = re.sub(r"^[-\s]+", "", row.description or "").strip().lower()
    matched_tokens = sum(1 for tok in tokens if _whole_word_token_matches(tok, clean_desc))
    starts_with = 1 if any(_whole_word_token_matches(tok, clean_desc[: len(tok) + 3]) and clean_desc.startswith(tok) for tok in tokens) else 0
    in_first_clause = 1 if any(_whole_word_token_matches(tok, clean_desc.split(" - ")[0][:60]) for tok in tokens) else 0
    is_parts = 1 if (
        "parts" in clean_desc
        or clean_desc.startswith("for ")
        or "used on " in clean_desc
        or "used in " in clean_desc
        or "used for " in clean_desc
        or "of a kind used" in clean_desc
    ) else 0
    needs_review_penalty = 0 if (not row.needs_review and row.customs_duty_pct is not None) else 1
    return (
        needs_review_penalty,
        -matched_tokens,
        -starts_with,
        -in_first_clause,
        is_parts,
        len(clean_desc),
        row.hs_code,
    )


def _breakdown_for_row(row: TariffLine) -> dict[str, str] | None:
    if row.needs_review or row.customs_duty_pct is None:
        return None
    return calculate_cascading_customs_taxes(
        customs_duty_pct=row.customs_duty_pct,
        additional_customs_duty_pct=row.additional_duty_pct,
        regulatory_duty_pct=row.regulatory_duty_pct,
        sales_tax_pct=row.sales_tax_pct,
        advance_income_tax_pct=row.income_tax_pct,
    ).to_dict()


def search_tariff_by_product(
    db: Session,
    query: str,
    *,
    product_hint: str | None = None,
) -> TariffLookupResult | None:
    """Look up ``tariff_lines`` by product keywords when no HS code is given."""
    tokens = _normalize_product_tokens(product_hint or "")
    if not tokens:
        tokens = _normalize_product_tokens(query or "")
    if not tokens:
        return None

    stmt = select(TariffLine)
    for tok in tokens:
        stmt = stmt.where(TariffLine.description.ilike(f"%{tok}%"))
    raw_rows = db.execute(stmt.limit(250)).scalars().all()
    rows = [
        r for r in raw_rows
        if all(_whole_word_token_matches(tok, r.description or "") for tok in tokens)
    ]

    if not rows and len(tokens) > 1:
        any_stmt = select(TariffLine).where(
            or_(*(TariffLine.description.ilike(f"%{tok}%") for tok in tokens))
        )
        fallback_rows = db.execute(any_stmt.limit(100)).scalars().all()
        rows = [
            r for r in fallback_rows
            if any(_whole_word_token_matches(tok, r.description or "") for tok in tokens)
        ]

    if not rows:
        return None

    ranked = sorted(rows, key=lambda r: _product_rank_key(r, tokens))
    best = ranked[0]
    breakdown = _breakdown_for_row(best)
    other_candidates = tuple(
        f"{r.hs_code} — {r.description} ("
        f"{f'{r.customs_duty_pct:g}% CD' if not r.needs_review and r.customs_duty_pct is not None else 'rate needs confirmation'}"
        f")"
        for r in ranked[1:5]
    )
    return TariffLookupResult(
        query_code=" ".join(tokens),
        matched=True,
        exact=True,
        hs_code=best.hs_code,
        description=best.description,
        customs_duty_pct=best.customs_duty_pct,
        chapter=best.chapter,
        source_page=best.source_page,
        tariff_year=best.tariff_year,
        needs_review=best.needs_review,
        candidates=other_candidates,
        cascading_tax_breakdown=breakdown,
    )


def extract_hs_code(text: str) -> str | None:
    """The first tariff-code-shaped number in free text, normalized to eight
    digits with no separator - or ``None`` if the text names no code."""
    match = _PCT_SHAPED.search(text or "")
    if not match:
        return None
    return f"{match.group(1)}{match.group(2)}"


def lookup_tariff(db: Session, code_or_prefix: str) -> TariffLookupResult:
    """Exact 8-digit match, else a 4/6-digit prefix search offering
    candidates, else no match. Never guesses a rate."""
    digits = re.sub(r"\D", "", code_or_prefix or "")

    if _EIGHT_DIGIT.match(digits):
        row = db.execute(select(TariffLine).where(TariffLine.hs_code == digits)).scalar_one_or_none()
        if row is None:
            return TariffLookupResult(query_code=digits, matched=False, exact=True)
        cascading_breakdown = _breakdown_for_row(row)
        return TariffLookupResult(
            query_code=digits,
            matched=True,
            exact=True,
            hs_code=row.hs_code,
            description=row.description,
            customs_duty_pct=row.customs_duty_pct,
            chapter=row.chapter,
            source_page=row.source_page,
            tariff_year=row.tariff_year,
            needs_review=row.needs_review,
            cascading_tax_breakdown=cascading_breakdown,
        )

    if len(digits) in (4, 6):
        rows = (
            db.execute(
                select(TariffLine)
                .where(TariffLine.hs_code.like(f"{digits}%"))
                .order_by(TariffLine.hs_code)
                .limit(_MAX_PREFIX_CANDIDATES)
            )
            .scalars()
            .all()
        )
        if not rows:
            return TariffLookupResult(query_code=digits, matched=False, exact=False)
        return TariffLookupResult(
            query_code=digits,
            matched=True,
            exact=False,
            candidates=tuple(f"{r.hs_code} — {r.description}" for r in rows),
        )

    return TariffLookupResult(query_code=digits or code_or_prefix, matched=False, exact=False)


def describe_for_prompt(result: TariffLookupResult) -> str:
    """A short factual block for the answer generator's SOURCES section -
    never prose the model wrote, only the looked-up row rendered as text."""
    if not result.matched:
        return f"No tariff entry was found for {result.query_code}."
    if result.exact:
        if result.needs_review or result.customs_duty_pct is None:
            return (
                f"HS code {result.hs_code}: {result.description} "
                f"(Pakistan Customs Tariff {result.tariff_year}, page {result.source_page}). "
                "The duty rate for this exact line could not be confidently read from the "
                "source document and needs manual confirmation."
            )
        parts = [
            f"HS code {result.hs_code}: {result.description}. Customs duty: "
            f"{result.customs_duty_pct:g}% (Pakistan Customs Tariff {result.tariff_year}, "
            f"page {result.source_page})."
        ]
        if result.cascading_tax_breakdown:
            b = result.cascading_tax_breakdown
            parts.append(
                "Illustrative standard import taxes (baseline statutory rates before "
                "any product-specific exemptions or SROs): "
                f"Additional Customs Duty {float(b['additional_customs_duty_pct']):g}%, "
                f"Sales Tax {float(b['sales_tax_pct']):g}%, "
                f"Value Addition Tax {float(b['value_addition_tax_pct']):g}%, "
                f"Advance Income Tax {float(b['advance_income_tax_pct']):g}% "
                f"(combined effective landed tax rate {float(b['effective_rate_pct']):g}%)."
            )
        if result.candidates:
            parts.append("Other matching entries: " + "; ".join(result.candidates) + ".")
        return " ".join(parts)
    listed = "; ".join(result.candidates)
    return f"No exact 8-digit match for {result.query_code}. Related entries: {listed}."
