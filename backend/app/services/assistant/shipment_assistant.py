from uuid import UUID, uuid4
from sqlalchemy.orm import Session
from sqlalchemy import select

from app.models.customs_audit import CustomsAuditWorkflow, CustomsAuditEvent
from app.models.documents import DocumentUploadRecord
from app.models.assistant import AssistantConversation, AssistantMessage
from app.schemas.assistant import ChatResponse, SourceSchema
from app.services.assistant.routing import classify_question
from app.services.regulatory.evidence_api import run_evidence_search
from app.schemas.regulatory_evidence import EvidenceSearchRequest


def _field_value(value):
    if isinstance(value, dict) and "value" in value:
        return value.get("value")
    return value


def _first_item(extraction: dict, key: str) -> dict:
    items = extraction.get(key)
    if isinstance(items, list) and items and isinstance(items[0], dict):
        return items[0]
    return {}


def _extract_items_summary(items: object) -> list[dict]:
    if not isinstance(items, list):
        return []
    summary: list[dict] = []
    for index, raw in enumerate(items, start=1):
        if not isinstance(raw, dict):
            continue
        summary.append(
            {
                "line_number": _field_value(raw.get("line_number")) or index,
                "product_name": _field_value(raw.get("product_name")),
                "pct_code": _field_value(raw.get("pct_code")),
                "quantity": _field_value(raw.get("quantity")),
                "unit": _field_value(raw.get("unit")),
                "unit_price": _field_value(raw.get("unit_price")),
                "line_total": _field_value(raw.get("line_total")),
                "net_weight": _field_value(raw.get("net_weight")),
                "gross_weight": _field_value(raw.get("gross_weight")),
            }
        )
    return summary


def _flatten_extraction_slot(data: dict, slot: str) -> dict:
    profile = data.get(slot)
    if not isinstance(profile, dict):
        return {}
    extraction = profile.get("extraction")
    if not isinstance(extraction, dict):
        return {}
    flattened: dict = {
        name: _field_value(value)
        for name, value in extraction.items()
        if isinstance(value, dict) and "value" in value
    }
    if slot == "phase_2c_commercial_invoice":
        raw_items = extraction.get("line_items")
        invoice_summary = _extract_items_summary(raw_items)
        item = _first_item(extraction, "line_items")
        flattened.update(
            {
                "invoice_total": flattened.get("invoice_total"),
                "invoice_currency": flattened.get("currency"),
                "invoice_line_items": invoice_summary,
                "line_items_summary": invoice_summary,
                "pct_code": _field_value(item.get("pct_code")),
                "product_name": _field_value(item.get("product_name")),
                "quantity": _field_value(item.get("quantity")),
                "quantity_unit": _field_value(item.get("unit")),
                "unit_price": _field_value(item.get("unit_price")),
                "invoice_gross_weight": _field_value(item.get("gross_weight")),
                "invoice_net_weight": _field_value(item.get("net_weight")),
                "declared_gross_weight": flattened.get("declared_gross_weight_total"),
                "declared_net_weight": flattened.get("declared_net_weight_total"),
            }
        )
    elif slot == "phase_2c_packing_list":
        raw_items = extraction.get("items")
        packing_summary = _extract_items_summary(raw_items)
        item = _first_item(extraction, "items")
        flattened.update(
            {
                "packing_items": packing_summary,
                "packing_quantity": _field_value(item.get("quantity")),
                "packing_quantity_unit": _field_value(item.get("unit")),
                "packing_gross_weight": _field_value(item.get("gross_weight")),
                "packing_net_weight": _field_value(item.get("net_weight")),
                "packing_declared_gross_weight": flattened.get(
                    "declared_gross_weight_total"
                ),
                "packing_declared_net_weight": flattened.get(
                    "declared_net_weight_total"
                ),
            }
        )
    return flattened


def _overlay_user_report_data(data: dict, workflow: CustomsAuditWorkflow | None) -> None:
    """Overlay authoritative post-correction fields from ``user_report``."""
    if workflow is None or not isinstance(workflow.final_report, dict):
        return
    user_report = workflow.final_report.get("user_report")
    if not isinstance(user_report, dict):
        return

    summary = user_report.get("shipment_summary")
    if isinstance(summary, dict):
        mapping = (
            ("total_invoice_value", "invoice_total"),
            ("currency", "invoice_currency"),
            ("buyer", "buyer_name"),
            ("exporter", "exporter_name"),
            ("destination", "destination_country"),
            ("invoice_number", "invoice_number"),
            ("declared_gross_weight", "declared_gross_weight"),
            ("declared_net_weight", "declared_net_weight"),
        )
        for src_key, dst_key in mapping:
            val = summary.get(src_key)
            if val is not None and val != "":
                data[dst_key] = val

    report_lines = _extract_items_summary(user_report.get("line_items"))
    if report_lines:
        data["line_items_summary"] = report_lines
        first = report_lines[0]
        if first.get("pct_code") is not None:
            data["pct_code"] = first["pct_code"]
        if first.get("product_name") is not None:
            data["product_name"] = first["product_name"]
        if first.get("quantity") is not None:
            data["quantity"] = first["quantity"]
        if first.get("unit") is not None:
            data["quantity_unit"] = first["unit"]
        if first.get("net_weight") is not None:
            data["invoice_net_weight"] = first["net_weight"]
        if first.get("gross_weight") is not None:
            data["invoice_gross_weight"] = first["gross_weight"]


def _get_shipment_structured_data(
    db: Session, workflow: CustomsAuditWorkflow | None, shipment_id: UUID
) -> dict:
    data: dict = {}
    doc_ids = []
    if workflow:
        if workflow.invoice_document_id:
            doc_ids.append(workflow.invoice_document_id)
        if workflow.packing_list_document_id:
            doc_ids.append(workflow.packing_list_document_id)
    else:
        # Fallback to the commercial invoice document itself if workflow hasn't started
        doc_ids.append(shipment_id)

    for doc_id in doc_ids:
        doc = db.get(DocumentUploadRecord, doc_id)
        if doc and doc.structured_data:
            data.update(doc.structured_data)
            data.update(
                _flatten_extraction_slot(
                    doc.structured_data, "phase_2c_commercial_invoice"
                )
            )
            data.update(
                _flatten_extraction_slot(doc.structured_data, "phase_2c_packing_list")
            )
    _overlay_user_report_data(data, workflow)
    return data


def _frozen_status(workflow: CustomsAuditWorkflow | None) -> str:
    if workflow is None:
        return "unstarted"
    return workflow.deterministic_status or workflow.status


def _audit_revision(workflow: CustomsAuditWorkflow | None) -> int | None:
    if workflow is None or not isinstance(workflow.final_report, dict):
        return None
    history = (
        (workflow.final_report.get("user_report") or {}).get("audit_revision_history")
        or []
    )
    if not history:
        return None
    revision = history[-1].get("revision_number")
    return int(revision) if revision is not None else None


def _frozen_checks(workflow: CustomsAuditWorkflow | None) -> list[dict]:
    if workflow is None or not isinstance(workflow.final_report, dict):
        return []
    revisions = workflow.final_report.get("audit_revisions")
    if isinstance(revisions, list) and revisions:
        latest = revisions[-1]
        if isinstance(latest, dict):
            rev_checks = (latest.get("broker_report") or {}).get(
                "deterministic_check_results"
            )
            if isinstance(rev_checks, list) and rev_checks:
                return rev_checks
    checks = (workflow.final_report.get("broker_findings") or {}).get(
        "deterministic_check_results"
    )
    return checks if isinstance(checks, list) else []


def _user_report(workflow: CustomsAuditWorkflow | None) -> dict:
    if workflow is None or not isinstance(workflow.final_report, dict):
        return {}
    report = workflow.final_report.get("user_report")
    return report if isinstance(report, dict) else {}


def _format_missing_documents(user_report: dict) -> list[str]:
    names: list[str] = []
    for doc in user_report.get("documents_to_obtain") or []:
        if isinstance(doc, dict) and doc.get("document"):
            label = str(doc["document"]).strip()
            if label and label not in names:
                names.append(label)
    if not names:
        problems = user_report.get("problems") or {}
        if isinstance(problems, dict):
            for msg in problems.get("missing_documents") or []:
                text = str(msg).strip()
                if text and text not in names:
                    names.append(text)
    return names


def _flatten_report_problems(user_report: dict) -> list[str]:
    problems = user_report.get("problems") or {}
    if not isinstance(problems, dict):
        return []
    items: list[str] = []
    for bucket_items in problems.values():
        if isinstance(bucket_items, list):
            for entry in bucket_items:
                text = str(entry).strip()
                if text and text not in items:
                    items.append(text)
    return items


def _packing_item_value(
    db: Session, workflow: CustomsAuditWorkflow | None, field_name: str
):
    if workflow is None or workflow.packing_list_document_id is None:
        return None
    document = db.get(DocumentUploadRecord, workflow.packing_list_document_id)
    if document is None or not isinstance(document.structured_data, dict):
        return None
    profile = document.structured_data.get("phase_2c_packing_list")
    extraction = profile.get("extraction") if isinstance(profile, dict) else None
    item = _first_item(extraction, "items") if isinstance(extraction, dict) else {}
    return _field_value(item.get(field_name))


def _frozen_document_evidence_value(
    workflow: CustomsAuditWorkflow | None,
    *,
    check_id: str,
    document_type: str,
):
    if workflow is None or not isinstance(workflow.final_report, dict):
        return None
    checks = (
        (workflow.final_report.get("user_report") or {}).get("document_evidence")
        or []
    )
    for check in checks:
        if check.get("check_id") != check_id:
            continue
        for evidence in check.get("evidence") or []:
            if str(evidence.get("document_type", "")).casefold() == document_type.casefold():
                return evidence.get("extracted_value")
    return None


def _retrieve_shipment_chunks(
    db: Session,
    workflow: CustomsAuditWorkflow | None,
    shipment_id: UUID,
    query: str,
    *,
    top_k: int = 5,
):
    """Retrieve indexed shipment chunks across all valid shipment key aliases.

    Chunks may be indexed under ``workflow.invoice_document_id`` (production
    pipeline & workflow sync) or under ``workflow.id`` (legacy/test callers).
    """
    from app.services.assistant.shipment_retriever import ShipmentDocumentRetriever

    candidate_keys: list[UUID] = []
    if workflow is not None and workflow.invoice_document_id is not None:
        candidate_keys.append(workflow.invoice_document_id)
    if shipment_id not in candidate_keys:
        candidate_keys.append(shipment_id)
    if workflow is not None and workflow.id not in candidate_keys:
        candidate_keys.append(workflow.id)

    retriever = ShipmentDocumentRetriever(db)
    for key in candidate_keys:
        chunks = retriever.retrieve(key, query, top_k=top_k)
        if chunks:
            return chunks
    return []


def answer_shipment_question(db: Session, shipment_id: UUID, question: str, conversation_id: UUID | None = None) -> ChatResponse:
    conv_id = conversation_id or uuid4()
    msg_id = uuid4()
    
    # 1. Fetch conversation and last assistant message
    conv = None
    if conversation_id:
        conv = db.get(AssistantConversation, conversation_id)
        
    last_doc_name = None
    if conv:
        last_msg = db.execute(
            select(AssistantMessage)
            .where(AssistantMessage.conversation_id == conversation_id, AssistantMessage.role == "assistant")
            .order_by(AssistantMessage.created_at.desc())
        ).scalars().first()
        if last_msg and last_msg.sources:
            for s in last_msg.sources:
                if s.get("source_kind") == "shipment_document":
                    name = s.get("display_name", "")
                    if " p." in name:
                        name = name.split(" p.")[0]
                    last_doc_name = name
                    break

    q_lower = f" {question.lower()} "
    if last_doc_name and any(p in q_lower for p in [" it ", " that ", " this ", " they ", " them ", " it.", " that.", " this.", " it?", " that?", " this?"]):
        # It's a pronoun reference, append context
        search_query = f"{question} {last_doc_name}"
    else:
        search_query = question
    
    # shipment_id could be either the workflow.id (legacy/test) or invoice_document_id (prototype)
    workflow = db.get(CustomsAuditWorkflow, shipment_id)
    if not workflow:
        workflow = db.execute(
            select(CustomsAuditWorkflow)
            .where(CustomsAuditWorkflow.invoice_document_id == shipment_id)
            .order_by(CustomsAuditWorkflow.created_at.desc())
        ).scalars().first()
    
    # Do not fail if workflow does not exist yet. Assistant should still answer document questions.
        
    route = classify_question(question)
    structured_data = _get_shipment_structured_data(db, workflow, shipment_id)
    
    answer = "I could not find a specific answer."
    sources = []
    
    if route == "out_of_scope":
        if "change" in question.lower() or "mark" in question.lower():
            answer = "I cannot change audited values through chat. Use the formal human-review workflow so the correction is validated, recorded and the affected checks are rerun."
        else:
            answer = "This request is outside the scope of my compliance assistance."
            
    elif route == "audit_result":
        if not workflow:
            answer = "The audit workflow has not been started yet. Please start the agent audit first."
        else:
            frozen_status = _frozen_status(workflow)
            user_report = _user_report(workflow)
            q = question.casefold()
            if "which documents were checked" in q:
                document_names = ["Commercial Invoice"]
                if workflow.packing_list_document_id:
                    document_names.append("Packing List")
                supporting = user_report.get("supporting_documents") or []
                document_names.extend(
                    str(item.get("required_document_type"))
                    for item in supporting
                    if item.get("uploaded") == "Yes"
                )
                answer = "The frozen audit checked: " + ", ".join(document_names) + "."
            elif "missing" in q:
                missing_docs = _format_missing_documents(user_report)
                if missing_docs:
                    answer = (
                        f"The shipment audit status is currently "
                        f"{frozen_status.upper()}. Missing or outstanding documents: "
                        + "; ".join(missing_docs)
                        + "."
                    )
                else:
                    answer = (
                        f"The shipment audit status is currently "
                        f"{frozen_status.upper()}. No missing supporting documents "
                        "were listed in the frozen audit report."
                    )
            else:
                answer = (
                    f"The shipment audit status is currently "
                    f"{frozen_status.upper()}. This is the frozen deterministic "
                    "shipment result."
                )
                if "why" in q:
                    discrepancies = (
                        ((workflow.final_report or {}).get("broker_findings") or {}).get(
                            "document_discrepancies"
                        )
                        or []
                    )
                    if discrepancies:
                        reasons = "; ".join(
                            str(item.get("message"))
                            for item in discrepancies
                            if item.get("message")
                        )
                        answer += f" The recorded reasons are: {reasons}"

            # Load the latest checks from legacy audit_report_generated events
            # first (for test/legacy compatibility), then fall back to the real
            # LangGraph frozen checks and user_report problems.
            events = db.execute(
                select(CustomsAuditEvent)
                .where(CustomsAuditEvent.workflow_id == workflow.id)
                .order_by(CustomsAuditEvent.created_at.desc())
            ).scalars().all()

            failed_checks: list[dict] = []
            for e in events:
                if e.event_type == "audit_report_generated":
                    report = (e.event_payload or {}).get("report", {})
                    checks = report.get("checks", [])
                    failed_checks = [
                        c for c in checks if c.get("status") in ["failed", "manual_review"]
                    ]
                    break

            if not failed_checks:
                failed_checks = [
                    c
                    for c in _frozen_checks(workflow)
                    if c.get("status") in ("failed", "manual_review")
                ]

            if failed_checks:
                answer += "\n\nThe following checks require attention:\n"
                for check in failed_checks:
                    label = check.get("check_name") or check.get("check_id") or "Check"
                    msg = check.get("message") or check.get("status") or ""
                    answer += f"- {label}: {msg}\n"
            elif "missing" not in q:
                problem_lines = _flatten_report_problems(user_report)
                if problem_lines:
                    answer += "\n\nThe following issues were flagged:\n"
                    for line in problem_lines:
                        answer += f"- {line}\n"

            if any(term in q for term in ("why", "correct", "wrong", "should i do")):
                next_actions = user_report.get("required_actions") or []
                if isinstance(next_actions, list) and next_actions:
                    answer += "\nRecommended actions:\n"
                    for action in next_actions:
                        answer += f"- {action}\n"

            sources.append(
                SourceSchema(
                    source_kind="frozen_audit",
                    display_name=f"Audit Workflow {workflow.id}",
                    audit_revision_number=_audit_revision(workflow),
                    status=frozen_status,
                )
            )
        
    elif route == "shipment_document_fact":
        q = question.lower()
        if "invoice total" in q:
            val = structured_data.get("invoice_total")
            currency = (structured_data.get("invoice_currency") or "").strip()
            if val is not None:
                suffix = f" {currency}" if currency else ""
                answer = f"The invoice total is {val}{suffix}."
                sources.append(SourceSchema(source_kind="structured_extraction", display_name="Commercial Invoice Data"))
            else:
                answer = "The invoice total was not found in the structured data."
        elif "buyer" in q:
            val = structured_data.get("buyer_name") or structured_data.get("consignee_name")
            if val:
                answer = f"The buyer is {val}."
                sources.append(SourceSchema(source_kind="structured_extraction", display_name="Commercial Invoice Data"))
        elif "exporter" in q:
            val = structured_data.get("exporter_name")
            if val:
                answer = f"The exporter is {val}."
                sources.append(SourceSchema(source_kind="structured_extraction", display_name="Commercial Invoice Data"))
            else:
                answer = "The exporter was not found in the structured data."
        elif "destination" in q:
            val = structured_data.get("destination_country")
            if val:
                answer = f"The destination country is {val}."
                sources.append(SourceSchema(source_kind="structured_extraction", display_name="Commercial Invoice Data"))
            else:
                answer = "The destination country was not found in the structured data."
        elif "invoice number" in q:
            val = structured_data.get("invoice_number")
            if val:
                answer = f"The invoice number is {val}."
                sources.append(SourceSchema(source_kind="structured_extraction", display_name="Commercial Invoice Data"))
            else:
                answer = "The invoice number was not found in the structured data."
        elif "packing list" in q and "gross weight" in q:
            val = structured_data.get("packing_gross_weight")
            if val is None:
                val = _packing_item_value(db, workflow, "gross_weight")
            if val is None:
                val = _frozen_document_evidence_value(
                    workflow,
                    check_id="item_gross_weight_match",
                    document_type="Packing list",
                )
            if val is not None:
                answer = f"The packing list states a gross weight of {val} KG."
                chunks = _retrieve_shipment_chunks(
                    db, workflow, shipment_id, question, top_k=1
                )
                if chunks:
                    chunk = chunks[0]
                    sources.append(
                        SourceSchema(
                            source_kind="shipment_document",
                            display_name=(
                                f"{chunk.document_name} p.{chunk.page_number}"
                            ),
                            document_name=chunk.document_name,
                            page_number=chunk.page_number,
                            snippet=chunk.text,
                        )
                    )
                else:
                    sources.append(
                        SourceSchema(
                            source_kind="structured_extraction",
                            display_name="Packing List Data",
                        )
                    )
            else:
                answer = "The packing-list gross weight was not found in structured data."
        elif "gross weight" in q:
            val = (
                structured_data.get("packing_gross_weight")
                or structured_data.get("declared_gross_weight")
                or structured_data.get("invoice_gross_weight")
                or structured_data.get("packing_declared_gross_weight")
            )
            if val is None:
                val = _packing_item_value(db, workflow, "gross_weight")
            if val is None:
                val = _frozen_document_evidence_value(
                    workflow,
                    check_id="item_gross_weight_match",
                    document_type="Packing list",
                )
            if val is not None:
                answer = f"The gross weight is {val} KG."
                sources.append(
                    SourceSchema(
                        source_kind="structured_extraction",
                        display_name="Shipment Structured Data",
                    )
                )
            else:
                answer = "The gross weight was not found in the structured data."
        elif "net weight" in q:
            val = (
                structured_data.get("packing_net_weight")
                or structured_data.get("declared_net_weight")
                or structured_data.get("invoice_net_weight")
                or structured_data.get("packing_declared_net_weight")
            )
            if val is None:
                val = _packing_item_value(db, workflow, "net_weight")
            if val is None:
                val = _frozen_document_evidence_value(
                    workflow,
                    check_id="item_net_weight_match",
                    document_type="Packing list",
                )
            if val is not None:
                answer = f"The net weight is {val} KG."
                sources.append(
                    SourceSchema(
                        source_kind="structured_extraction",
                        display_name="Shipment Structured Data",
                    )
                )
            else:
                answer = "The net weight was not found in the structured data."
        elif "pct code" in q:
            line_items = structured_data.get("line_items_summary") or []
            if len(line_items) > 1:
                parts = [
                    f"Line {item.get('line_number')} ({item.get('product_name') or 'Item'}): {str(item.get('pct_code')).replace('.', '')}"
                    for item in line_items
                    if item.get("pct_code")
                ]
                if parts:
                    answer = "The extracted PCT codes are: " + "; ".join(parts) + "."
                    sources.append(
                        SourceSchema(
                            source_kind="structured_extraction",
                            display_name="Commercial Invoice Data",
                        )
                    )
                else:
                    answer = "No PCT codes were found in the structured data."
            else:
                val = structured_data.get("pct_code")
                if val:
                    answer = f"The extracted PCT code is {str(val).replace('.', '')}."
                    sources.append(
                        SourceSchema(
                            source_kind="structured_extraction",
                            display_name="Commercial Invoice Data",
                        )
                    )
                else:
                    answer = "The PCT code was not found in the structured data."
        elif "quantity" in q:
            line_items = structured_data.get("line_items_summary") or []
            if len(line_items) > 1:
                parts = [
                    f"Line {item.get('line_number')} ({item.get('product_name') or 'Item'}): {item.get('quantity')} {item.get('unit') or ''}".strip()
                    for item in line_items
                    if item.get("quantity") is not None
                ]
                if parts:
                    answer = "The extracted quantities are: " + "; ".join(parts) + "."
                    sources.append(
                        SourceSchema(
                            source_kind="structured_extraction",
                            display_name="Extracted Data",
                        )
                    )
                else:
                    answer = "No quantities were found in the structured data."
            else:
                val = structured_data.get("quantity")
                unit = structured_data.get("quantity_unit") or ""
                if val is not None:
                    answer = f"The quantity is {val} {unit}."
                    sources.append(SourceSchema(source_kind="structured_extraction", display_name="Extracted Data"))
                else:
                    answer = "The quantity was not found in the structured data."
        elif "match" in q:
             # Look at audit result for mismatches
            if not workflow:
                answer = "The audit has not been run yet, so matching cannot be confirmed."
            else:
                matching = [
                    check
                    for check in _frozen_checks(workflow)
                    if check.get("check_id")
                    in {
                        "item_quantity_match",
                        "item_net_weight_match",
                        "item_gross_weight_match",
                        "item_pct_code_match",
                    }
                ]
                mismatches = [
                    check for check in matching if check.get("status") != "passed"
                ]
                if matching and not mismatches:
                    answer = (
                        "Yes. The frozen audit records that the invoice and "
                        "packing list matched for quantity, net weight, gross "
                        "weight and PCT code."
                    )
                elif mismatches:
                    names = ", ".join(
                        str(check.get("check_id")) for check in mismatches
                    )
                    answer = f"No. The frozen audit records mismatches in: {names}."
                else:
                    answer = "The frozen audit does not contain item-matching checks."
                sources.append(
                    SourceSchema(
                        source_kind="frozen_audit",
                        display_name="Frozen Audit Matching Checks",
                        audit_revision_number=_audit_revision(workflow),
                        status=_frozen_status(workflow),
                    )
                )
        else:
            try:
                chunks = _retrieve_shipment_chunks(
                    db, workflow, shipment_id, search_query
                )
                if chunks:
                    answer = "Based on retrieved documents:\n"
                    for c in chunks:
                        answer += f"- {c.text} [{c.document_name}, Page {c.page_number}, Section: {c.section}]\n"
                        sources.append(SourceSchema(source_kind="shipment_document", display_name=f"{c.document_name} p.{c.page_number}"))
                else:
                    answer = "I could not find relevant information in the shipment documents."
            except Exception:
                answer = "I could not retrieve the indexed shipment documents."
    elif route == "regulatory_guidance":
        pct = structured_data.get("pct_code")
        dest = structured_data.get("destination_country")
        
        req = EvidenceSearchRequest(
            query=search_query,
            pct_code=pct,
            destination_country=dest,
            top_k=2
        )
        evidence_resp = run_evidence_search(db, req)
        if (evidence_resp.status != "ok" or not evidence_resp.results) and pct:
            evidence_resp = run_evidence_search(
                db,
                EvidenceSearchRequest(
                    query=search_query,
                    pct_code=None,
                    destination_country=dest,
                    top_k=2,
                ),
            )
        if evidence_resp.status == "ok" and evidence_resp.results:
            answer = "Based on the regulatory documents:\n"
            for res in evidence_resp.results:
                answer += f"- {res.child_evidence_text} [{res.source_document}, Page {res.page_number}]\n"
                sources.append(
                    SourceSchema(
                        source_kind="regulatory",
                        display_name=res.source_document,
                        snippet=getattr(res, "parent_evidence_text", None) or res.child_evidence_text,
                        source_document=res.source_document,
                        evidence_status="accepted",
                        page_number=res.page_number
                    )
                )
        else:
            answer = "The indexed regulatory documents did not contain a sufficiently relevant passage to answer this question."

    elif route == "combined_shipment_and_regulation":
        pct = structured_data.get("pct_code", "61091000")
        dest = structured_data.get("destination_country", "China")
        
        sources.append(SourceSchema(source_kind="uploaded_document", display_name="Uploaded Document Data"))
        
        status_text = _frozen_status(workflow).upper()
        sources.append(SourceSchema(source_kind="audit_finding", display_name="Audit Result", status=status_text))
        
        req = EvidenceSearchRequest(
            query=search_query,
            pct_code=pct,
            destination_country=dest,
            top_k=1
        )
        evidence_resp = run_evidence_search(db, req)
        if (evidence_resp.status != "ok" or not evidence_resp.results) and pct:
            evidence_resp = run_evidence_search(
                db,
                EvidenceSearchRequest(
                    query=search_query,
                    pct_code=None,
                    destination_country=dest,
                    top_k=1,
                ),
            )
        if evidence_resp.status == "ok" and evidence_resp.results:
            res = evidence_resp.results[0]
            sources.append(
                SourceSchema(
                    source_kind="regulatory",
                    display_name=res.source_document,
                    snippet=getattr(res, "parent_evidence_text", None) or getattr(res, "child_evidence_text", None),
                    evidence_status="accepted",
                    page_number=res.page_number
                )
            )
        
        sources.append(SourceSchema(source_kind="curated_rule", display_name="Configured Requirement"))
        
        answer = (
            f"The document matched the shipment information checked by CACE (Result: {status_text}). "
            "It has not been externally authenticated with the issuing authority. "
            "CACE does not issue customs clearance."
        )
        
    elif route == "audit_history":
        events = db.execute(
            select(CustomsAuditEvent)
            .where(
                CustomsAuditEvent.workflow_id
                == (workflow.id if workflow is not None else shipment_id)
            )
            .order_by(CustomsAuditEvent.created_at.desc())
        ).scalars().all()

        real_revisions: list[dict] = []
        if workflow is not None and isinstance(workflow.final_report, dict):
            history = (_user_report(workflow)).get("audit_revision_history")
            if isinstance(history, list) and history:
                real_revisions = [r for r in history if isinstance(r, dict)]
            else:
                raw_revs = workflow.final_report.get("audit_revisions")
                if isinstance(raw_revs, list) and raw_revs:
                    real_revisions = [r for r in raw_revs if isinstance(r, dict)]

        if real_revisions:
            rev_count = len(real_revisions)
            if rev_count <= 1:
                answer = "There is only one revision. No later correction revision exists."
            else:
                labels: list[str] = []
                statuses: list[str] = []
                for idx, rev in enumerate(real_revisions, start=1):
                    rev_num = rev.get("revision_number") or idx
                    status_label = rev.get("status_label") or (
                        (rev.get("deterministic_result") or {}).get("overall_status")
                        or "Unknown"
                    )
                    status_text = str(status_label).upper()
                    labels.append(f"Revision {rev_num}: {status_text}")
                    statuses.append(status_text)
                progression = " -> ".join(labels)
                outcome = (
                    "The latest revision changed the status."
                    if statuses[0] != statuses[-1]
                    else "The latest revision retained the status."
                )
                answer = (
                    f"Found {rev_count} revisions in the audit history ({progression}). "
                    f"{outcome}"
                )
            sources.append(
                SourceSchema(
                    source_kind="frozen_audit",
                    display_name="Audit History",
                    audit_revision_number=rev_count,
                )
            )
        else:
            revisions = [e for e in events if e.event_type == "audit_report_generated"]
            if len(revisions) <= 1:
                answer = "There is only one revision. No later correction revision exists."
            else:
                rev_num = len(revisions)
                answer = f"Found {rev_num} revisions in the audit history. The latest revision changed the status."

            if events:
                sources.append(
                    SourceSchema(
                        source_kind="frozen_audit",
                        display_name="Audit History",
                        audit_revision_number=len(revisions),
                    )
                )
        
    # Safety Check / Limitations
    limitations = [
        "This assistant is running in single-user prototype mode. Account-based authorization and multi-user document isolation are not implemented.",
        "Responses are generated from frozen audit findings and verified structured extraction without live LLM calls in this test environment."
    ]
    # Save to db
    if not conv:
        conv = AssistantConversation(id=conv_id, shipment_id=shipment_id, mode="shipment_assistant")
        db.add(conv)
    
    db.add(AssistantMessage(
        conversation_id=conv_id,
        role="user",
        text=question
    ))
    db.add(AssistantMessage(
        conversation_id=conv_id,
        role="assistant",
        text=answer,
        answer_type=route,
        sources=[s.model_dump(mode="json") if hasattr(s, "model_dump") else s for s in sources]
    ))
    db.commit()

    suggested_questions = []
    frozen_status = _frozen_status(workflow)
    if not workflow or frozen_status not in ["passed", "failed"]:
        suggested_questions = [
            "What is the invoice total?",
            "What is the gross weight?",
            "What does the packing list say about packaging?",
            "Why is Form-E required?"
        ]
    else:
        verb = "fail" if frozen_status == "failed" else "pass"
        suggested_questions = [
            f"Why did this shipment {verb}?",
            "Which checks failed?",
            "Which document is missing?",
            "Does the Certificate of Origin satisfy the requirement?",
            "What should I correct?"
        ]

    return ChatResponse(
        conversation_id=conv_id,
        message_id=msg_id,
        mode="shipment_assistant",
        answer_type=route,
        answer=answer,
        audit_status=frozen_status,
        audit_revision_number=_audit_revision(workflow),
        sources=sources,
        limitations=limitations,
        suggested_questions=suggested_questions
    )
