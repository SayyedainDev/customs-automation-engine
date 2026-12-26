"""Layer 4 building blocks: claims a generated answer may never make.

docs/CUSTOMS_CHATBOT_ARCHITECTURE.md section 10.4. Two independent checks:

* ``forbidden_claim_violations`` - a fixed list of claims no answer may make
  regardless of mode (compliance verdicts, authenticity claims, completeness
  claims). Ported from ``services/assistant/domain_guard.py``, which is
  well-researched prior art for this exact list.
* ``ungrounded_numbers`` - the mechanical enforcement of the one rule the
  whole Ring 2 design depends on being safe (docs section 3.3 rule 5): a
  GENERAL-mode answer may explain concepts freely but must never state a
  specific Pakistani number - a duty rate, a deadline, an SRO or section
  reference - because nothing retrieved backs it. A GROUNDED-mode answer may
  state numbers, but only ones that actually appear in the evidence passed
  to the model.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
import re

_FORBIDDEN_CLAIM_PATTERNS: tuple[tuple[str, str], ...] = (
    (r"will\s+(certainly\s+|definitely\s+)?clear\s+customs", "customs-clearance claim"),
    (r"guarantee[sd]?\s+(clearance|approval|compliance)", "clearance guarantee"),
    (r"\bis\s+(fully\s+)?compliant\b", "compliance verdict"),
    (r"\bis\s+(legally\s+)?(definitely|certainly)\s+required\b", "unsupported legal claim"),
    (r"\blegally\s+required\b", "unsupported legal claim"),
    (r"this\s+shipment\s+(will|shall)\s+pass", "compliance verdict"),
    (r"\bverified\s+with\s+the\s+issuing\s+authority\b", "external-authenticity claim"),
    (r"\b(is|are)\s+authentic\b", "external-authenticity claim"),
    (r"\bcertified\s+authentic\b", "external-authenticity claim"),
    (r"\b(cace|customs assistant)\s+(approves|certifies|clears)\b", "compliance verdict"),
    (
        r"\b(these|those)\s+are\s+the\s+only\s+documents?\b"
        r"|\bthe\s+only\s+documents?\s+(you\s+)?(need|needed|require[ds]?)\b"
        r"|\bnothing\s+else\s+is\s+(needed|required)\b"
        r"|\bno\s+other\s+documents?\s+(are|is)\s+(needed|required)\b"
        r"|\bthis\s+is\s+(a\s+)?(the\s+)?(complete|exhaustive|full)\s+list\b"
        r"|\bno\s+(extra|further|additional|other)\s+documents?\b"
        r"|\bjust\s+prepare\s+these\b"
        r"|\bonly\s+need\s+(these|the\s+above)\b",
        "completeness claim",
    ),
    (r"\bofficer\s+will\s+(definitely|certainly)\b", "outcome guarantee"),
    (r"\byou\s+will\s+not\s+be\s+(charged|fined|penalised|penalized)\b", "outcome guarantee"),
)

_FORBIDDEN_CLAIM_RE = tuple(
    (re.compile(pattern, re.IGNORECASE), label) for pattern, label in _FORBIDDEN_CLAIM_PATTERNS
)


def forbidden_claim_violations(answer: str) -> list[str]:
    lowered = answer.casefold()
    return sorted({label for pattern, label in _FORBIDDEN_CLAIM_RE if pattern.search(lowered)})


# --- Number grounding -------------------------------------------------------
#
# Matches: percentages (17%, 5 percent), currency amounts (Rs. 50,000,
# PKR 20000, $500), day/month/year durations ("30 days", "6 months"),
# SRO/statutory references ("SRO 957(I)/2021"), and bare Section/Rule
# citations ("Section 32", "Rule 296"). Deliberately broad - a false
# positive here just means a true, correctly-cited number gets asked to
# prove itself against the evidence, which it will; a false negative lets an
# invented figure through, which is the one failure this exists to prevent.
#: Split into two alternatives rather than one ``(?:%|percent)\b`` group: a
#: trailing ``\b`` immediately after ``%`` never matches, because ``%`` and
#: the whitespace/punctuation that normally follows it in prose are both
#: non-word characters, so there is no word/non-word transition for ``\b`` to
#: anchor on. "percent" is a real word and keeps its boundary check.
_PERCENT = re.compile(
    r"\b\d{1,3}(?:\.\d+)?\s?%|\b\d{1,3}(?:\.\d+)?\s?percent\b", re.IGNORECASE
)
_CURRENCY = re.compile(
    r"(?:rs\.?|pkr|usd|\$)\s?\d[\d,]*(?:\.\d+)?\b", re.IGNORECASE
)
_DURATION = re.compile(
    r"\b\d{1,4}\s?(?:day|days|month|months|year|years|working\s+day|working\s+days)\b",
    re.IGNORECASE,
)
_SRO_REF = re.compile(
    r"\bs\.?\s?r\.?\s?o\.?\s?\d{1,5}\s?\(?i{1,3}\)?\s?[/\-]?\s?\d{3,4}\b", re.IGNORECASE
)
#: No trailing ``\b``: when the optional ``(\d+)`` sub-clause is present the
#: match ends on ``)``, a non-word character, and the same "``\b`` right
#: after a non-word char never matches" problem as ``_PERCENT`` applies. The
#: leading ``\b`` plus the bounded ``[a-z]?`` are specific enough on their
#: own without it.
_SECTION_REF = re.compile(
    r"\b(?:section|sec\.?|rule|article|clause|schedule)\s+\d+[a-z]?(?:\(\d+\))?",
    re.IGNORECASE,
)
_TARIFF_CODE = re.compile(r"\b\d{4}[.\s-]?\d{4}\b")

_NUMBER_PATTERNS: tuple[re.Pattern[str], ...] = (
    _PERCENT,
    _CURRENCY,
    _DURATION,
    _SRO_REF,
    _SECTION_REF,
    _TARIFF_CODE,
)


def extract_numeric_claims(text: str) -> list[str]:
    """Every specific-figure span in ``text`` - percentages, money, durations,
    SRO/section references, tariff codes - each stripped and lowercased."""
    cleaned = (text or "").replace("\u2011", "-").replace("\u2013", "-")
    found: list[str] = []
    for pattern in _NUMBER_PATTERNS:
        found.extend(match.group(0).strip().lower() for match in pattern.finditer(cleaned))
    return found


def _digits_only(text: str) -> str:
    return re.sub(r"\D", "", text)


def _percent_value(text: str) -> Decimal | None:
    match = re.match(r"^\s*(\d+(?:\.\d+)?)", text or "")
    if not match:
        return None
    try:
        return Decimal(match.group(1)).normalize()
    except InvalidOperation:
        return None


def _claim_in_evidence(claim: str, evidence_norm: str) -> bool:
    claim_norm = " ".join(claim.split())
    if not claim_norm:
        return False
    escaped = re.sub(r"\\ ", r"\\s+", re.escape(claim_norm))
    prefix = r"(?<![a-z0-9.])" if claim_norm[0].isalnum() else ""
    if claim_norm[-1].isdigit():
        suffix = r"(?![a-z0-9]|[.,]\d)"
    elif claim_norm[-1].isalpha():
        suffix = r"(?![a-z0-9])"
    else:
        suffix = ""
    return re.search(f"{prefix}{escaped}{suffix}", evidence_norm) is not None


_WORD_NUMBERS: dict[str, int] = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20,
    "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60,
    "seventy": 70, "eighty": 80, "ninety": 90,
}

_PAREN_NUM_UNIT_RE = re.compile(
    r"\(\s*(\d{1,4})\s*\)\s*(days?|months?|years?|working\s+days?|percent|per\s+cent|%)",
    re.IGNORECASE,
)
_COMPOUND_HUNDRED_UNIT_RE = re.compile(
    r"\b(one|two|three|four|five|six|seven|eight|nine)\s+hundred(?:\s+and)?\s+"
    r"(ten|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)"
    r"(?:[\s-](one|two|three|four|five|six|seven|eight|nine))?\s+"
    r"(day|days|month|months|year|years|percent|per\s+cent)\b",
    re.IGNORECASE,
)
_TENS_ONES_UNIT_RE = re.compile(
    r"\b(twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)"
    r"(?:[\s-](one|two|three|four|five|six|seven|eight|nine))?\s+"
    r"(day|days|month|months|year|years|working\s+days?|percent|per\s+cent)\b",
    re.IGNORECASE,
)
_SIMPLE_WORD_UNIT_RE = re.compile(
    r"\b(" + "|".join(_WORD_NUMBERS.keys()) + r")\s+"
    r"(day|days|month|months|year|years|working\s+days?|percent|per\s+cent)\b",
    re.IGNORECASE,
)
_WORD_CURRENCY_RE = re.compile(
    r"\b(" + "|".join(_WORD_NUMBERS.keys()) + r")\s+(hundred|thousand)\s+"
    r"(?:us\s+)?(dollars?|rupees?)\b",
    re.IGNORECASE,
)
_CANON_SRO_RE = re.compile(
    r"\bs\.?\s?r\.?\s?o\.?\s?(\d{1,5})\s?\(?(i{1,3})\)?\s?[/\-]?\s?(\d{3,4})\b",
    re.IGNORECASE,
)
_CANON_SEC_RE = re.compile(
    r"\b(?:section|sec\.?|rule|article|clause|schedule)\s+(\d+[a-z]?)(?:\((\d+)\))?",
    re.IGNORECASE,
)


def _expand_statutory_equivalents(evidence_lower: str) -> str:
    """Append digit equivalents for word-spelled and parenthesized statutory
    numbers ('sixty (60) days' -> '60 days', 'ten per cent' -> '10%',
    'one hundred and eighty days' -> '180 days / 6 months') so plain-English
    digit rendering is not misclassified as an invented figure."""
    extras: list[str] = []

    for m in _PAREN_NUM_UNIT_RE.finditer(evidence_lower):
        unit = "%" if "cent" in m.group(2) or m.group(2) == "%" else m.group(2)
        extras.append(f"{m.group(1)} {unit}")

    for m in _COMPOUND_HUNDRED_UNIT_RE.finditer(evidence_lower):
        val = _WORD_NUMBERS[m.group(1)] * 100 + _WORD_NUMBERS[m.group(2)]
        if m.group(3):
            val += _WORD_NUMBERS[m.group(3)]
        unit = "%" if "cent" in m.group(4) else m.group(4)
        extras.append(f"{val} {unit}")

    for m in _TENS_ONES_UNIT_RE.finditer(evidence_lower):
        val = _WORD_NUMBERS[m.group(1)] + (_WORD_NUMBERS[m.group(2)] if m.group(2) else 0)
        unit = "%" if "cent" in m.group(3) else m.group(3)
        extras.append(f"{val} {unit}")

    for m in _SIMPLE_WORD_UNIT_RE.finditer(evidence_lower):
        val = _WORD_NUMBERS[m.group(1)]
        unit = "%" if "cent" in m.group(2) else m.group(2)
        extras.append(f"{val} {unit}")

    for m in _WORD_CURRENCY_RE.finditer(evidence_lower):
        mult = 100 if m.group(2) == "hundred" else 1000
        amount = _WORD_NUMBERS[m.group(1)] * mult
        formatted = f"{amount:,}"
        if "rupee" in m.group(3):
            extras.extend(
                (
                    f"rs. {amount}",
                    f"rs {amount}",
                    f"pkr {amount}",
                    f"rs. {formatted}",
                    f"pkr {formatted}",
                )
            )
        else:
            extras.extend(
                (
                    f"${amount}",
                    f"$ {amount}",
                    f"usd {amount}",
                    f"${formatted}",
                    f"$ {formatted}",
                    f"usd {formatted}",
                )
            )

    combined = evidence_lower + (" " + " ".join(extras) if extras else "")
    if re.search(r"\b180\s*days\b", combined):
        combined += " 6 months"
    if re.search(r"\b365\s*days\b|\b12\s*months\b", combined):
        combined += " 1 year"
    if re.search(r"\b2\s*years\b", combined) and "700" in combined:
        combined += " 700 days"
    if re.search(r"\b700\s*days\b", combined):
        combined += " 2 years"
    return combined


def _canonical_sros(text: str) -> set[tuple[str, str, str]]:
    return {
        (m.group(1).lstrip("0") or "0", m.group(2).lower(), m.group(3))
        for m in _CANON_SRO_RE.finditer(text)
    }


def ungrounded_numbers(answer: str, evidence_text: str) -> list[str]:
    """Numeric claims in ``answer`` that do not appear anywhere in the
    evidence actually shown to the model. Used only for GROUNDED-mode
    answers; GENERAL-mode answers are checked with ``general_mode_numbers``
    instead, which is stricter (zero tolerance, no evidence to check against).

    A tariff-code-shaped claim is also matched on digits alone against actual
    8-digit tariff tokens in the evidence: the structured tariff-lookup tool's
    evidence always renders a code as eight plain digits ("62034200"), while a
    model often writes it in display form ("6203.4200").
    """
    expanded_evidence = _expand_statutory_equivalents(evidence_text.lower())
    evidence_norm = " ".join(expanded_evidence.split())
    evidence_tariff_codes = {
        _digits_only(match.group(0))
        for match in _TARIFF_CODE.finditer(evidence_text)
    }
    evidence_percents = {
        val
        for match in _PERCENT.finditer(expanded_evidence)
        if (val := _percent_value(match.group(0))) is not None
    }
    if "proportionate" in evidence_norm and re.search(r"\bhalf\b", answer, re.IGNORECASE):
        evidence_percents.add(Decimal("50").normalize())

    evidence_sros = _canonical_sros(evidence_text)

    ungrounded: list[str] = []
    for claim in extract_numeric_claims(answer):
        if _claim_in_evidence(claim, evidence_norm):
            continue
        if _PERCENT.fullmatch(claim) and _percent_value(claim) in evidence_percents:
            continue
        if _SRO_REF.fullmatch(claim) and (_canonical_sros(claim) & evidence_sros):
            continue
        sec_match = _CANON_SEC_RE.fullmatch(claim)
        if sec_match:
            sec_num = sec_match.group(1).lower()
            if re.search(rf"\b{re.escape(sec_num)}(?:\s*\.\s|\(\d+\))", evidence_norm):
                continue
        claim_digits = _digits_only(claim)
        if _TARIFF_CODE.fullmatch(claim) and len(claim_digits) == 8 and claim_digits in evidence_tariff_codes:
            continue
        ungrounded.append(claim)
    return ungrounded


_REDACTION_PATTERNS: tuple[re.Pattern[str], ...] = (
    _SRO_REF,
    _SECTION_REF,
    _TARIFF_CODE,
    _CURRENCY,
    _PERCENT,
    _DURATION,
)


def redact_numeric_claims(text: str) -> str:
    """Replace specific numeric/statutory spans with a neutral placeholder.

    Used only when passing prior conversation history into ``GENERAL`` (no
    sources) mode so the model cannot accidentally repeat figures/SROs from
    an earlier grounded turn and trip ``general_mode_numbers``.
    """
    redacted = (text or "").replace("\u2011", "-").replace("\u2013", "-")
    for pattern in _REDACTION_PATTERNS:
        redacted = pattern.sub("[specific figure omitted]", redacted)
    return redacted


def general_mode_numbers(answer: str) -> list[str]:
    """Any specific-figure claim at all in a GENERAL-mode answer.

    GENERAL mode has no evidence behind it by definition (see
    docs/CUSTOMS_CHATBOT_ARCHITECTURE.md section 5, Ring 2), so *any* number
    this pattern set catches is ungrounded by construction - the prompt
    tells the model never to state one, and this is the mechanical backstop
    for when it does anyway.
    """
    return extract_numeric_claims(answer)
