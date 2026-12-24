"""Curated, filtered discovery of official documents relevant to the 5 products.

Only documents relevant to the supported textile PCT codes are ingested. The
large 93-page Export Policy Order is filtered page-by-page to textile-relevant
pages, so the complete regulatory archive is never ingested wholesale.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from app.services.compliance.pct_catalog import (
    non_raw_material_codes,
    supported_pct_codes,
)

PROJECT_ROOT = Path(__file__).resolve().parents[4]
REG = PROJECT_ROOT / "regulatory_data"

# Derived from the supported-PCT catalog so ingestion tags every supported
# code, not a stale copy of the original five.
ALL_CODES = list(supported_pct_codes())
NON_RAW_COTTON = list(non_raw_material_codes())

# A base-order page is kept only if it mentions cotton/textiles or a covered code.
_SUPPORTED_HEADINGS = "|".join(sorted({code[:4] for code in ALL_CODES}))
_TEXTILE_RELEVANCE = re.compile(
    rf"cotton|textile|yarn|fabric|garment|apparel|{_SUPPORTED_HEADINGS}|Sr\.?\s*No\.?\s*9|Schedule[-\s]*II",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class RegulatorySource:
    key: str
    kind: str  # "text_file" | "pdf_pages" | "product_requirements_json"
    path: Path
    source_document: str
    issuing_authority: str
    document_type: str
    validation_status: str
    source_url: str | None = None
    sro_number: str | None = None
    default_pct_codes: list[str] = field(default_factory=list)
    issue_date: date | None = None
    effective_date: date | None = None
    #: Provenance kind, recorded rather than guessed at display time.
    source_kind: str = "unclassified_source"
    #: "current" | "superseded" | "historical_reference"
    currency_status: str = "current"
    #: The textile page filter exists for the 93-page Export Policy Order, of
    #: which only a minority of pages concern textiles. A document that is
    #: wholly on-topic (a PSW export-declaration manual) must not be filtered
    #: by it, or nearly every page is discarded for not saying "cotton".
    restrict_to_textile_pages: bool = True
    #: Inclusive 1-based page window. Used for the tariff, where only the
    #: textile chapters are indexed rather than all 327 pages.
    page_range: tuple[int, int] | None = None
    #: "default" (blank-line paragraph blocks) | "section_aware" (numbered
    #: statute sections - see chunking.split_by_sequential_numbered_headings).
    #: Only "default" and "section_aware" exist yet; "clause"/"tariff_row"/
    #: "faq" from docs/CUSTOMS_CHATBOT_ARCHITECTURE.md section 6.2 are not
    #: implemented here (the tariff has its own separate structured path,
    #: services/customs_chat/knowledge/tariff_parser.py, and curated FAQ
    #: content is not yet ingested through this module).
    chunk_strategy: str = "default"


@dataclass(frozen=True)
class SourceUnit:
    text: str
    page_number: int | None
    section: str | None
    pct_codes: list[str]


def discover_sources() -> list[RegulatorySource]:
    """Return the curated, textile-relevant official document set."""
    return [
        RegulatorySource(
            key="sro_2486_2025_raw_cotton",
            kind="text_file",
            path=REG
            / "processed/commerce/export_policy/validated_text/"
            "sro_2486_i_2025_amendment_to_export_policy_order_2022_validated.txt",
            source_document="SRO 2486(I)/2025 — amendment to Export Policy Order, 2022",
            issuing_authority="Government of Pakistan, Ministry of Commerce",
            document_type="export_policy_amendment",
            validation_status="verified",
            source_url="https://www.commerce.gov.pk/sros/",
            sro_number="2486(I)/2025",
            default_pct_codes=["52010090"],
            issue_date=date(2025, 12, 23),
            source_kind="official_regulation",
            currency_status="current",
        ),
        RegulatorySource(
            key="sro_561_2023_epo_amendment",
            kind="text_file",
            path=REG
            / "processed/commerce/export_policy/validated_text/"
            "sro_561_i_2023_amendment_to_export_policy_order_2022_validated.txt",
            source_document="SRO 561(I)/2023 — amendment to Export Policy Order, 2022",
            issuing_authority="Government of Pakistan, Ministry of Commerce",
            document_type="export_policy_amendment",
            validation_status="partially_verified",
            source_url="https://www.commerce.gov.pk/sros/",
            sro_number="561(I)/2023",
            default_pct_codes=[],
            issue_date=date(2023, 5, 15),
            source_kind="official_regulation",
            currency_status="current",
        ),
        RegulatorySource(
            key="sro_1087_2023_epo_amendment",
            kind="text_file",
            path=REG
            / "processed/commerce/export_policy/validated_text/"
            "sro_1087_i_2023_amendment_to_export_policy_order_2022_validated.txt",
            source_document="SRO 1087(I)/2023 — amendment to Export Policy Order, 2022",
            issuing_authority="Government of Pakistan, Ministry of Commerce",
            document_type="export_policy_amendment",
            validation_status="verified",
            source_url="https://www.commerce.gov.pk/sros/",
            sro_number="1087(I)/2023",
            default_pct_codes=[],
            issue_date=date(2023, 8, 18),
            source_kind="official_regulation",
            currency_status="current",
        ),
        RegulatorySource(
            key="sro_629_2024_epo_amendment",
            kind="text_file",
            path=REG
            / "processed/commerce/export_policy/validated_text/"
            "sro_629_i_2024_amendment_to_export_policy_order_2022_validated.txt",
            source_document="SRO 629(I)/2024 — amendment to Export Policy Order, 2022",
            issuing_authority="Government of Pakistan, Ministry of Commerce",
            document_type="export_policy_amendment",
            validation_status="partially_verified",
            source_url="https://www.commerce.gov.pk/sros/",
            sro_number="629(I)/2024",
            default_pct_codes=[],
            issue_date=date(2024, 4, 30),
            source_kind="official_regulation",
            currency_status="current",
        ),
        RegulatorySource(
            key="sro_1021_2024_epo_amendment",
            kind="text_file",
            path=REG
            / "processed/commerce/export_policy/validated_text/"
            "sro_1021_i_2024_amendment_to_export_policy_order_2022_validated.txt",
            source_document="SRO 1021(I)/2024 — amendment to Export Policy Order, 2022",
            issuing_authority="Government of Pakistan, Ministry of Commerce",
            document_type="export_policy_amendment",
            validation_status="verified",
            source_url="https://www.commerce.gov.pk/sros/",
            sro_number="1021(I)/2024",
            default_pct_codes=[],
            issue_date=date(2024, 7, 11),
            source_kind="official_regulation",
            currency_status="current",
        ),
        RegulatorySource(
            key="sro_705_2025_epo_amendment",
            kind="text_file",
            path=REG
            / "processed/commerce/export_policy/validated_text/"
            "sro_705_i_2025_amendment_to_export_policy_order_2022_validated.txt",
            source_document="SRO 705(I)/2025 — amendment to Export Policy Order, 2022",
            issuing_authority="Government of Pakistan, Ministry of Commerce",
            document_type="export_policy_amendment",
            validation_status="partially_verified",
            source_url="https://www.commerce.gov.pk/sros/",
            sro_number="705(I)/2025",
            default_pct_codes=[],
            issue_date=date(2025, 4, 18),
            source_kind="official_regulation",
            currency_status="current",
        ),
        RegulatorySource(
            key="sro_1727_2025_epo_amendment",
            kind="text_file",
            path=REG
            / "processed/commerce/export_policy/validated_text/"
            "sro_1727_i_2025_amendment_to_export_policy_order_2022_validated.txt",
            source_document="SRO 1727(I)/2025 — amendment to Export Policy Order, 2022",
            issuing_authority="Government of Pakistan, Ministry of Commerce",
            document_type="export_policy_amendment",
            validation_status="verified",
            source_url="https://www.commerce.gov.pk/sros/",
            sro_number="1727(I)/2025",
            default_pct_codes=[],
            issue_date=date(2025, 9, 8),
            source_kind="official_regulation",
            currency_status="current",
        ),
        RegulatorySource(
            key="sro_1902_2025_epo_amendment",
            kind="text_file",
            path=REG
            / "processed/commerce/export_policy/validated_text/"
            "sro_1902_i_2025_amendment_to_export_policy_order_2022_validated.txt",
            source_document="SRO 1902(I)/2025 — amendment to Export Policy Order, 2022",
            issuing_authority="Government of Pakistan, Ministry of Commerce",
            document_type="export_policy_amendment",
            validation_status="partially_verified",
            source_url="https://www.commerce.gov.pk/sros/",
            sro_number="1902(I)/2025",
            default_pct_codes=[],
            issue_date=date(2025, 10, 2),
            source_kind="official_regulation",
            currency_status="current",
        ),
        RegulatorySource(
            key="epo_2022_base_order",
            kind="pdf_pages",
            path=REG
            / "raw/commerce/export_policy/base_order/"
            "export_policy_order_2022_sro_544_i_2022.pdf",
            source_document="Export Policy Order, 2022 — SRO 544(I)/2022",
            issuing_authority="Government of Pakistan, Ministry of Commerce",
            document_type="export_policy_order",
            validation_status="partially_verified",
            source_url=(
                "https://www.commerce.gov.pk/wp-content/uploads/2022/04/"
                "EPO-2022-SRO-544-2022-dt.22.4.22.pdf"
            ),
            sro_number="544(I)/2022",
            default_pct_codes=ALL_CODES,
            issue_date=date(2022, 4, 22),
            source_kind="official_policy",
            currency_status="current",
        ),
        RegulatorySource(
            key="tipp_textile_product_requirements",
            kind="product_requirements_json",
            path=REG
            / "raw/psw/textile_product_requirements/textile_product_requirements.json",
            source_document="PSW/TIPP textile product export requirements (curated)",
            issuing_authority="Pakistan Single Window / TIPP (curated)",
            document_type="product_requirements_structured",
            validation_status="partially_verified",
            source_url="https://tipp.gov.pk/index.php?id=173&r=searchProcedure%2Fview1",
            default_pct_codes=ALL_CODES,
            source_kind="curated_rule_summary",
            currency_status="current",
        ),
        RegulatorySource(
            key="customs_chat_curated_guidance",
            kind="curated_guidance_dir",
            path=REG / "curated/guidance",
            source_document="CACE curated plain-English guidance (general customs concepts)",
            issuing_authority="CACE (curated, not an official government source)",
            document_type="curated_guidance_faq",
            # "needs_review" is not a recognised value in VERIFIED_STATUSES
            # (services/regulatory/retrieval.py) and would silently exclude
            # every entry from retrieval's default verified_only gate.
            # "partially_verified" matches the existing curated TIPP source's
            # own status and passes that gate; the real "not yet reviewed by
            # a subject-matter expert" caveat lives in each entry's own
            # frontmatter (verification_status: needs_sme_review) instead.
            validation_status="partially_verified",
            source_url=None,
            default_pct_codes=[],
            source_kind="curated_rule_summary",
            currency_status="current",
            restrict_to_textile_pages=False,
            chunk_strategy="faq",
        ),
        # --- Informational sources for the regulatory assistant --------------
        #
        # These three carry no PCT tags and are never a compliance basis: the
        # deterministic engine reads its rules from the compliance rule files,
        # not from the retrieval corpus. They are here because the assistant is
        # asked about PSW export declarations, electronic certificates of
        # origin and export procedures, and until now the corpus held nothing
        # on any of them - every such question returned "no relevant evidence"
        # while the PDF that answers it sat unindexed on disk.
        #
        # All three are digital PDFs with directly extractable text (no OCR
        # stage, so none of the unresolved OCR defects that block the other
        # Export Policy Order amendments), are marked "included" in
        # document_manifest.json, and are wholly on-topic - so the textile page
        # filter, which exists for the mostly-non-textile base order, is off.
        RegulatorySource(
            key="psw_single_declaration_exports_manual",
            kind="pdf_pages",
            path=REG
            / "raw/psw/single_declaration_export/"
            "psw_user_manual_single_declaration_exports.pdf",
            source_document="PSW User Manual - Single Declaration (Exports)",
            issuing_authority="Pakistan Single Window",
            document_type="psw_user_manual",
            validation_status="partially_verified",
            source_url="https://psw.gov.pk/media/Manuals/PSW-User-Manual-SD-Exports.pdf",
            default_pct_codes=[],
            source_kind="official_manual",
            currency_status="current",
            restrict_to_textile_pages=False,
        ),
        RegulatorySource(
            key="psw_tdap_electronic_certificate_of_origin_manual",
            kind="pdf_pages",
            path=REG
            / "raw/psw/user_manuals/tdap/"
            "psw_tdap_electronic_certificate_of_origin_form_issuance_traders_process"
            "_user_manual.pdf",
            source_document=(
                "PSW User Manual - TDAP Electronic Certificate of Origin / Form "
                "Issuance (Traders Process)"
            ),
            issuing_authority="Pakistan Single Window",
            document_type="psw_user_manual",
            validation_status="partially_verified",
            # No official URL is recorded for this file in the acquisition
            # manifest. Left unset rather than guessed at.
            source_url=None,
            default_pct_codes=[],
            source_kind="official_manual",
            currency_status="current",
            restrict_to_textile_pages=False,
        ),
        RegulatorySource(
            key="tdap_new_exporters_guide_part_a",
            kind="pdf_pages",
            path=REG
            / "raw/tdap/export_document_guides/"
            "tdap_new_exporters_guide_part_a_export_procedures_2020.pdf",
            source_document=(
                "TDAP Step-by-Step Guide for New Exporters - Part A: Export "
                "Procedures (2020)"
            ),
            issuing_authority=(
                "Trade Development Authority of Pakistan, Ministry of Commerce"
            ),
            document_type="tdap_exporter_guide",
            validation_status="partially_verified",
            source_url=None,
            default_pct_codes=[],
            issue_date=date(2020, 11, 1),
            source_kind="official_manual",
            # document_manifest.json records this as dated and non-authoritative
            # for current product-specific compliance. Kept as clearly labelled
            # historical guidance rather than passed off as current procedure.
            currency_status="historical_reference",
            restrict_to_textile_pages=False,
        ),
        # --- Legal and procedural foundation --------------------------------
        #
        # The Customs Act and the current Customs Rules are what export
        # procedure questions actually rest on, and neither was indexed. They
        # are large, which is why they arrive together with the persistent
        # PostgreSQL lexical index (migration 013): candidate generation now
        # happens in the database, so corpus size no longer sets query latency.
        RegulatorySource(
            key="customs_act_1969",
            kind="pdf_pages",
            path=REG / "raw/fbr/customs_act/customs_act_1969_updated_2025.pdf",
            source_document="Customs Act, 1969 (updated 2025)",
            issuing_authority="Government of Pakistan, Federal Board of Revenue",
            document_type="customs_act",
            validation_status="partially_verified",
            source_url="https://www.fbr.gov.pk/",
            default_pct_codes=[],
            source_kind="official_regulation",
            currency_status="current",
            restrict_to_textile_pages=False,
            # Cross-validated against this document's own table of contents
            # during development (see chunking.py's module-level note): 248
            # real numbered sections recovered correctly out of a
            # similarly-sized total, with amendment-history citation
            # markers correctly excluded. Not activated for
            # customs_rules_2001 below - same heading shape, not
            # independently re-validated there yet.
            chunk_strategy="section_aware",
        ),
        RegulatorySource(
            key="customs_rules_2001",
            kind="pdf_pages",
            path=REG
            / "raw/fbr/customs_rules/"
            "customs_rules_2001_sro_450_i_2001_updated_2025_08_31.pdf",
            source_document="Customs Rules, 2001 - SRO 450(I)/2001 (updated 31 August 2025)",
            issuing_authority="Government of Pakistan, Federal Board of Revenue",
            document_type="customs_rules",
            validation_status="partially_verified",
            source_url="https://www.fbr.gov.pk/",
            sro_number="450(I)/2001",
            default_pct_codes=[],
            source_kind="official_procedure",
            currency_status="current",
            restrict_to_textile_pages=False,
        ),
        # The tariff is 327 pages of mostly non-textile schedules. Only the
        # contiguous chapter 50-63 window is indexed: it is the part that
        # describes the goods CACE supports, and it is where every supported
        # code's description and page number was verified from.
        RegulatorySource(
            key="pakistan_customs_tariff_textile_chapters",
            kind="pdf_pages",
            path=REG / "raw/fbr/pct/pakistan_customs_tariff_fy_2025_26.pdf",
            source_document=(
                "Pakistan Customs Tariff FY 2025-26 - textile chapters 50-63"
            ),
            issuing_authority="Government of Pakistan, Federal Board of Revenue",
            document_type="tariff_schedule",
            validation_status="partially_verified",
            source_url="https://www.fbr.gov.pk/",
            default_pct_codes=list(ALL_CODES),
            source_kind="official_tariff",
            currency_status="current",
            restrict_to_textile_pages=False,
            page_range=(131, 164),
        ),
        RegulatorySource(
            key="psw_single_declaration_imports_manual",
            kind="pdf_pages",
            path=REG
            / "raw/psw/single_declaration_import/"
            "psw_user_manual_single_declaration_imports.pdf",
            source_document="PSW User Manual - Single Declaration (Imports)",
            issuing_authority="Pakistan Single Window",
            document_type="psw_user_manual",
            validation_status="partially_verified",
            source_url="https://www.psw.gov.pk/media//Innovations/SD-Imports_sldr.pdf",
            default_pct_codes=[],
            issue_date=date(2022, 8, 17),
            source_kind="official_manual",
            currency_status="current",
            restrict_to_textile_pages=False,
        ),
        RegulatorySource(
            key="fbr_export_facilitation_scheme_2021",
            kind="pdf_pages",
            path=REG
            / "raw/fbr/export_facilitation_scheme/"
            "efs_rules_2021_updated_2026_06_17.pdf",
            source_document=(
                "Export Facilitation Scheme Rules 2021 - SRO 957(I)/2021 "
                "(updated 17 June 2026)"
            ),
            issuing_authority="Government of Pakistan, Federal Board of Revenue",
            document_type="sro",
            validation_status="partially_verified",
            source_url=(
                "https://download1.fbr.gov.pk/Docs/"
                "20266171464838384UpdatedEFSRules-2021Ason17.06.2026.pdf"
            ),
            sro_number="957(I)/2021",
            default_pct_codes=[],
            issue_date=date(2021, 7, 30),
            source_kind="official_regulation",
            currency_status="current",
            restrict_to_textile_pages=False,
        ),
        RegulatorySource(
            key="fbr_import_of_vehicles_brochure",
            kind="pdf_pages",
            path=REG
            / "raw/fbr/vehicles/"
            "fbr_import_of_vehicles_brochure_2020.pdf",
            source_document="FBR Import of Vehicles — Taxpayer's Facilitation Guide",
            issuing_authority="Government of Pakistan, Federal Board of Revenue",
            document_type="customs_manual",
            validation_status="partially_verified",
            source_url=(
                "https://download1.fbr.gov.pk/Docs/"
                "20206311682712Brochure-Vehcilesprocedure_Updated-02.06.2020_.pdf"
            ),
            default_pct_codes=[],
            issue_date=date(2020, 6, 2),
            source_kind="official_manual",
            currency_status="current",
            restrict_to_textile_pages=False,
        ),
        RegulatorySource(
            key="fbr_mobile_devices_dirbs_cgo_01_2024",
            kind="pdf_pages",
            path=REG
            / "raw/fbr/mobile_dirbs/"
            "cgo_01_2024_mobile_devices_dirbs.pdf",
            source_document=(
                "FBR Customs General Order No. 01 of 2024 — Regularization of "
                "Unregistered Mobile Devices (DIRBS)"
            ),
            issuing_authority="Government of Pakistan, Federal Board of Revenue",
            document_type="procedure",
            validation_status="partially_verified",
            source_url=(
                "https://download1.fbr.gov.pk/Docs/"
                "20243221135610629CGO-01-2024.pdf"
            ),
            default_pct_codes=[],
            issue_date=date(2024, 3, 21),
            source_kind="official_procedure",
            currency_status="current",
            restrict_to_textile_pages=False,
        ),
        RegulatorySource(
            key="fbr_fifth_schedule_2026_27",
            kind="pdf_pages",
            path=REG
            / "raw/fbr/fifth_schedule/"
            "fifth_schedule_customs_act_2026_27.pdf",
            source_document=(
                "Fifth Schedule to the Customs Act, 1969 (updated 30 June 2026)"
            ),
            issuing_authority="Government of Pakistan, Federal Board of Revenue",
            document_type="tariff_schedule",
            validation_status="partially_verified",
            source_url=(
                "https://download1.fbr.gov.pk/Docs/"
                "2026825118858478FifthSchedule2026-27.pdf"
            ),
            default_pct_codes=[],
            issue_date=date(2026, 6, 30),
            source_kind="official_tariff",
            currency_status="current",
            restrict_to_textile_pages=False,
        ),
        RegulatorySource(
            key="import_policy_order_2022_core",
            kind="pdf_pages",
            path=REG
            / "raw/commerce/import_policy/"
            "import_policy_order_2022_sro_545_i_2022.pdf",
            source_document="Import Policy Order, 2022 — SRO 545(I)/2022 (consolidated)",
            issuing_authority="Government of Pakistan, Ministry of Commerce",
            document_type="import_policy_order",
            validation_status="partially_verified",
            source_url="https://www.tipp.gov.pk/upload/files/legal_20261119112048.pdf",
            sro_number="545(I)/2022",
            default_pct_codes=[],
            issue_date=date(2022, 4, 22),
            source_kind="official_policy",
            currency_status="current",
            restrict_to_textile_pages=False,
            page_range=(1, 30),
        ),
        RegulatorySource(
            key="import_policy_order_2022_appendices",
            kind="pdf_pages",
            path=REG
            / "raw/commerce/import_policy/"
            "import_policy_order_2022_sro_545_i_2022.pdf",
            source_document=(
                "Import Policy Order, 2022 — SRO 545(I)/2022 "
                "(Appendices E-O: Vehicles & Special Regimes)"
            ),
            issuing_authority="Government of Pakistan, Ministry of Commerce",
            document_type="import_policy_order",
            validation_status="partially_verified",
            source_url="https://www.tipp.gov.pk/upload/files/legal_20261119112048.pdf",
            sro_number="545(I)/2022",
            default_pct_codes=[],
            issue_date=date(2022, 4, 22),
            source_kind="official_policy",
            currency_status="current",
            restrict_to_textile_pages=False,
            page_range=(481, 529),
        ),
        RegulatorySource(
            key="fbr_baggage_rules_2006",
            kind="pdf_pages",
            path=REG
            / "raw/fbr/baggage/"
            "baggage_rules_2006_sro_666_i_2006.pdf",
            source_document="Baggage Rules, 2006 — SRO 666(I)/2006",
            issuing_authority="Government of Pakistan, Federal Board of Revenue",
            document_type="sro",
            validation_status="partially_verified",
            source_url=(
                "https://download1.fbr.gov.pk/SROs/"
                "2024129141213475172006sro666.pdf"
            ),
            sro_number="666(I)/2006",
            default_pct_codes=[],
            issue_date=date(2006, 6, 28),
            effective_date=date(2006, 7, 1),
            source_kind="official_regulation",
            currency_status="current",
            restrict_to_textile_pages=False,
        ),
        RegulatorySource(
            key="sro_209_2009_textile_duty_drawback",
            kind="pdf_pages",
            path=REG
            / "raw/fbr/export_sros/"
            "sro_209_i_2009_textile_duty_drawback_rates.pdf",
            source_document=(
                "SRO 209(I)/2009 — Duty Drawback Rates on Export of Textile and Allied Products"
            ),
            issuing_authority="Government of Pakistan, Federal Board of Revenue",
            document_type="sro",
            validation_status="partially_verified",
            source_url="https://download1.fbr.gov.pk/SROS/2009sro209.pdf",
            sro_number="209(I)/2009",
            default_pct_codes=[],
            issue_date=date(2009, 3, 5),
            effective_date=date(2009, 3, 5),
            source_kind="official_regulation",
            currency_status="historical_reference",
            restrict_to_textile_pages=False,
        ),
        RegulatorySource(
            key="sro_2335_2025_eds_exemption",
            kind="text_file",
            path=REG
            / "processed/fbr/export_sros/"
            "sro_2335_i_2025_export_development_surcharge_exemption_validated.txt",
            source_document=(
                "SRO 2335(I)/2025 — Exemption of Export Development Surcharge on Exports"
            ),
            issuing_authority="Government of Pakistan, Ministry of Finance and Revenue",
            document_type="sro",
            validation_status="verified",
            source_url=(
                "https://download1.fbr.gov.pk/SROs/"
                "202512213124315719SRO2335(I)-2025dated01.12.2025.pdf"
            ),
            sro_number="2335(I)/2025",
            default_pct_codes=list(ALL_CODES),
            issue_date=date(2025, 12, 1),
            effective_date=date(2025, 12, 1),
            source_kind="official_regulation",
            currency_status="current",
        ),
    ]


_VALIDATION_HEADER_RE = re.compile(
    r"^(?:VALIDATED TEXT DERIVATIVE|The original OCR text remains unchanged.*|"
    r"Legal validation is limited.*|===\s*Page\s+\d+\s+of\s+\d+\s*===|"
    r"Validation status:.*|Validation note:.*)\s*$",
    re.MULTILINE,
)


def _iter_text_file(source: RegulatorySource) -> Iterator[SourceUnit]:
    raw_text = source.path.read_text(encoding="utf-8")
    cleaned = _VALIDATION_HEADER_RE.sub("", raw_text).strip()
    text = cleaned or raw_text
    yield SourceUnit(
        text=text,
        page_number=1,
        section=source.sro_number and f"SRO {source.sro_number}",
        pct_codes=list(source.default_pct_codes),
    )


def _iter_pdf_pages(source: RegulatorySource) -> Iterator[SourceUnit]:
    import fitz  # type: ignore[import-untyped]  # PyMuPDF (project dependency)

    document = fitz.open(source.path)
    try:
        first, last = source.page_range or (1, document.page_count)
        for index in range(document.page_count):
            if not (first <= index + 1 <= last):
                continue
            page = document[index]
            page_text = page.get_text()
            if not page_text or not page_text.strip():
                continue  # no extractable text on this page
            if source.restrict_to_textile_pages and not _TEXTILE_RELEVANCE.search(
                page_text
            ):
                continue  # relevance filter: skip non-textile pages
            yield SourceUnit(
                text=page_text,
                page_number=index + 1,
                section=f"page {index + 1}",
                pct_codes=list(source.default_pct_codes),
            )
    finally:
        document.close()


def _render_product(product: dict) -> str:
    lines: list[str] = []
    lines.append(f"Product: {product.get('simple_product_name')} "
                 f"(PCT {product.get('display_pct_code')}, {product.get('pct_code')}).")
    export_status = product.get("export_status", {})
    lines.append(f"Export status: {export_status.get('value')} — {export_status.get('note', '')}".strip())
    for key, label in (
        ("licence_required", "Licence"),
        ("permit_required", "Permit"),
        ("certificate_required", "Certificate"),
        ("approval_required", "Approval"),
    ):
        req = product.get(key) or {}
        details = req.get("details") or req.get("verification_status") or req.get("value")
        lines.append(f"{label} required: value={req.get('value')}; {details}")
    conditions = product.get("conditions") or []
    if conditions:
        lines.append("Conditions:")
        lines.extend(f"- {c}" for c in conditions)
    legal_basis = product.get("legal_basis") or []
    if legal_basis:
        lines.append("Legal basis: " + "; ".join(legal_basis))
    urls = product.get("source_urls") or []
    if urls:
        lines.append("Official sources: " + "; ".join(urls))
    return "\n".join(lines)


def _iter_product_requirements(source: RegulatorySource) -> Iterator[SourceUnit]:
    data = json.loads(source.path.read_text(encoding="utf-8"))

    # Common export clearance (Form-E, commercial invoice, packing list).
    common = data["common_export_clearance"]
    common_text = (
        "Common export clearance (all textile products).\n"
        f"Responsible agency: {common['responsible_government_agency']}.\n"
        f"Procedure: {common['procedure']}.\n"
        "Supporting documents required for export clearance:\n"
        + "\n".join(f"- {d}" for d in common["supporting_documents"])
        + f"\nOfficial source: {common['source_url']}"
    )
    yield SourceUnit(common_text, None, "common_export_clearance", list(ALL_CODES))

    # Conditional certificate of origin (China / other destinations).
    coo = data["conditional_certificate_of_origin"]
    coo_lines = [
        "Conditional certificate of origin for textile exports.",
        f"Responsible agency: {coo['responsible_government_agency']}.",
        f"Requirement: {coo['requirement']}",
        f"Applies to selected codes: {', '.join(coo['applies_to_selected_codes'])}.",
    ]
    for procedure in coo["destination_procedures"]:
        coo_lines.append(
            f"- {procedure['destination_or_scheme']}: certificate_required="
            f"{procedure['certificate_required']}; source {procedure.get('source_url')}"
        )
    yield SourceUnit("\n".join(coo_lines), None, "conditional_certificate_of_origin", list(NON_RAW_COTTON))

    # One unit per product.
    for product in data["products"]:
        yield SourceUnit(
            _render_product(product),
            None,
            f"product {product.get('pct_code')}",
            [product.get("pct_code")],
        )


def _parse_curated_frontmatter(raw: str) -> tuple[dict, str]:
    """Split a curated guidance markdown file into (frontmatter, body).

    A file with no ``---``-delimited frontmatter is treated as body text
    with empty metadata rather than raising, so a malformed file degrades to
    an unlabelled entry instead of breaking ingestion for every other file.
    """
    if not raw.startswith("---"):
        return {}, raw.strip()
    _, _, rest = raw.partition("---")
    frontmatter_text, separator, body = rest.partition("---")
    if not separator:
        return {}, raw.strip()
    import yaml

    metadata = yaml.safe_load(frontmatter_text) or {}
    return (metadata if isinstance(metadata, dict) else {}), body.strip()


def _iter_curated_guidance_dir(source: RegulatorySource) -> Iterator[SourceUnit]:
    """docs/CUSTOMS_CHATBOT_ARCHITECTURE.md section 6.3: one plain-English
    Q&A entry per file under ``regulatory_data/curated/guidance/``, each its
    own retrieval unit so it matches a user's question almost word-for-word.
    Every entry currently on disk carries ``verification_status:
    needs_sme_review`` in its frontmatter - a first draft, not
    subject-matter-expert-reviewed content, and it should keep saying so
    until that review happens.
    """
    for path in sorted(source.path.glob("*.md")):
        metadata, body = _parse_curated_frontmatter(path.read_text(encoding="utf-8"))
        if not body:
            continue
        question = metadata.get("question") or path.stem.replace("-", " ")
        entry_id = metadata.get("id") or path.stem
        text = f"Q: {question}\n\nA: {body}"
        yield SourceUnit(
            text=text,
            page_number=None,
            section=entry_id,
            pct_codes=[],
        )


def iter_units(source: RegulatorySource) -> Iterator[SourceUnit]:
    if source.kind == "text_file":
        yield from _iter_text_file(source)
    elif source.kind == "pdf_pages":
        yield from _iter_pdf_pages(source)
    elif source.kind == "product_requirements_json":
        yield from _iter_product_requirements(source)
    elif source.kind == "curated_guidance_dir":
        yield from _iter_curated_guidance_dir(source)
    else:  # pragma: no cover - guarded by discover_sources
        raise ValueError(f"Unknown source kind: {source.kind}")
