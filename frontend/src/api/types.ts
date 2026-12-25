export type ComplianceStatus =
  | "passed"
  | "failed"
  | "manual_review"
  | "not_applicable";

export type WorkflowStatus =
  | "created"
  | "running"
  | "awaiting_human_review"
  | "resuming"
  | "completed"
  | "rejected"
  | "failed";

export interface DocumentUploadResponse {
  document_id: string;
  original_filename: string;
  stored_filename: string;
  size_bytes: number;
  status: string;
}

export interface DocumentExtractionResponse {
  document_id: string;
  status: string;
  page_count: number;
  character_count: number;
}

export interface HighlightBox {
  x0: number;
  y0: number;
  x1: number;
  y1: number;
  left_pct: number;
  top_pct: number;
  width_pct: number;
  height_pct: number;
  text: string;
  match_type: string;
}

export interface DocumentPagePreviewResponse {
  document_id: string;
  original_filename: string;
  page_number: number;
  page_count: number;
  page_width: number;
  page_height: number;
  image_url: string;
  word_count: number;
  highlight_query?: string | null;
  highlights: HighlightBox[];
}

export interface DocumentMetadata {
  document_id: string;
  original_filename: string;
  stored_filename: string;
  file_extension: string;
  content_type: string;
  size_bytes: number;
  status: string;
  page_count: number | null;
  character_count: number | null;
  extracted_at: string | null;
  structured_extraction_status: string;
  structured_extracted_at: string | null;
  uploaded_at: string;
}

export interface ExtractedField<T = unknown> {
  value: T | null;
  source_document_id?: string;
  source_page?: number | null;
  extraction_method?: string;
  confidence?: string | number;
  ocr_confidence?: string | number | null;
  validation_status?: string;
  validation_note?: string;
  derivation_method?: string | null;
}

export interface ComplianceCheck {
  check_id: string;
  check_name: string;
  status: ComplianceStatus;
  message: string;
  pct_code?: string | null;
  required_document?: string | null;
  source_document?: string | null;
  sro_number?: string | null;
  source_url?: string | null;
  source_page?: number | null;
  issuing_authority?: string | null;
  validation_status?: string | null;
}

export interface CrossDocumentCheck {
  check_id: string;
  check_name: string;
  status: ComplianceStatus;
  message: string;
  invoice_source_page?: number | null;
  packing_list_source_page?: number | null;
}

export interface ComplianceResult {
  overall_status: ComplianceStatus;
  checks?: ComplianceCheck[];
  executable_rule_checks?: ComplianceCheck[];
}

export interface LineDutyEstimate {
  hs_code: string;
  currency?: string | null;
  rate_source: string;
  tariff_year?: string | null;
  source_page?: number | null;
  breakdown: Record<string, string>;
}

export interface DutyEstimationSummary {
  total_assessed_value: string;
  total_customs_duty: string;
  total_additional_customs_duty: string;
  total_regulatory_duty: string;
  total_sales_tax: string;
  total_value_addition_tax: string;
  total_advance_income_tax: string;
  total_duties_and_taxes: string;
  total_landed_cost: string;
  effective_rate_pct: string;
  lines_estimated: number;
  total_lines: number;
  currency?: string | null;
  basis_note: string;
}

export interface RemediationStep {
  priority: number;
  owner:
    | "exporter_in_house"
    | "bank_or_psw"
    | "issuing_authority"
    | "compliance_reviewer";
  category:
    | "document_discrepancy"
    | "arithmetic_error"
    | "regulatory_blocker"
    | "external_document"
    | "manual_confirmation";
  title: string;
  action: string;
  score_impact: number;
}

export interface ClearanceReadinessSummary {
  readiness_score: number;
  readiness_band:
    | "ready_for_filing"
    | "awaiting_external_documents"
    | "needs_human_confirmation"
    | "blocked_document_defect";
  port_hold_risk: "low" | "medium" | "high";
  headline: string;
  in_house_fixes_count: number;
  external_documents_count: number;
  manual_confirmations_count: number;
  remediation_steps: RemediationStep[];
}

export interface PipelineExecutionTelemetry {
  extraction_mode: string;
  processing_time_ms: number;
  documents_processed: number;
  cache_hits: number;
  fields_from_deterministic: number;
  fields_from_llm: number;
  llm_calls: number;
  tokens_used: number;
  estimated_tokens_saved: number;
}

export interface ShipmentItemResult {
  item_reference: string;
  product_name: string | null;
  pct_code: string | null;
  match_status: string;
  match_strategy: string | null;
  match_note: string;
  status: ComplianceStatus;
  item_checks: CrossDocumentCheck[];
  compliance: ComplianceResult | null;
  fields_requiring_manual_review: string[];
  duty_estimate?: LineDutyEstimate | null;
}

export interface OutstandingDocument {
  document_type: string;
  display_name: string;
  requirement: "required" | "conditional";
  reasons: string[];
  sources: string[];
}

export interface SupportingDocumentResult {
  claimed_document_type: string;
  canonical_document_type: string;
  document_id: string | null;
  uploaded: boolean;
  state: string;
  detected_document_type?: string | null;
  content_status: ComplianceStatus;
  presence_status?:
    | "shipment_matched"
    | "shipment_mismatched"
    | "unresolved"
    | "invalid"
    | "missing";
  extraction_summary?: string | null;
  required_action?: string | null;
  checks: CrossDocumentCheck[];
}

export interface MultiLineShipmentResponse {
  review_revision_id: string;
  /** Strict customs verdict: outstanding paperwork still blocks submission. */
  overall_status: ComplianceStatus;
  is_compliant: boolean;
  rule_data_version: string;
  commercial_invoice_document_id: string;
  packing_list_document_id: string;
  invoice: Record<string, ExtractedField | unknown[]>;
  packing_list: Record<string, ExtractedField | unknown[]>;
  page_reviews: Array<Record<string, unknown>>;
  shipment_level_checks: CrossDocumentCheck[];
  items: ShipmentItemResult[];
  fields_requiring_manual_review: string[];
  supporting_documents: SupportingDocumentResult[];
  /** Verdict on the two uploaded documents alone. */
  document_review_status: ComplianceStatus;
  outstanding_documents: OutstandingDocument[];
  clearance_readiness?: ClearanceReadinessSummary | null;
  duty_estimation_summary?: DutyEstimationSummary | null;
  pipeline_telemetry?: PipelineExecutionTelemetry | null;
}

export interface MultiLineShipmentRequest {
  review_revision_id: string;
  commercial_invoice_document_id: string;
  packing_list_document_id: string;
  shipment_date?: string | null;
  letter_of_credit_date?: string | null;
  additional_uploaded_document_types: string[];
  supporting_documents: Array<{
    document_type: string;
    document_id: string;
  }>;
}

export interface WorkflowStatusResponse {
  workflow_id: string;
  thread_id: string;
  status: WorkflowStatus;
  current_node: string | null;
  deterministic_status: string | null;
  requires_human_review: boolean;
  rule_data_version: string | null;
  vector_index_version: string | null;
  final_report: Record<string, unknown> | null;
  errors: unknown[] | null;
  created_at: string | null;
  completed_at: string | null;
  review_revision_id?: string | null;
  invoice_document_id?: string | null;
  packing_list_document_id?: string | null;
}

export interface WorkflowListResponse {
  workflows: WorkflowStatusResponse[];
}

export interface DisputedFieldDetail {
  field_path: string;
  document_type: string;
  document_id: string | null;
  page: number | null;
  value: unknown;
  confidence: number | null;
  extraction_method: string | null;
  correction_basis?: string;
}

export interface MissingDocumentPrompt {
  document_type: string;
  display_name: string;
  requirement: string;
}

export interface ReviewTaskResponse {
  task_id: string;
  workflow_id: string;
  status: string;
  reason: string;
  disputed_fields: unknown[];
  requested_actions: unknown[];
  evidence: unknown[];
  deterministic_status: string | null;
  created_at: string | null;
  review_task_id: string | null;
  revision_number: number | null;
  reason_code: string | null;
  title: string | null;
  plain_language_question: string | null;
  disputed_field_details: DisputedFieldDetail[];
  affected_check_ids: string[];
  missing_documents?: MissingDocumentPrompt[];
}

export interface SubmitCorrectionRequest {
  action: "confirm_extracted_value" | "correct_extracted_value";
  field_path: string;
  original_value?: unknown;
  corrected_value: unknown;
  reviewer_reference: string;
  reason: string;
  source?: string;
}

export interface AuditEvent {
  event_type: string;
  node_name: string | null;
  actor_type: string;
  actor_reference: string | null;
  previous_state_hash?: string | null;
  new_state_hash: string | null;
  event_payload: Record<string, unknown> | null;
  created_at: string | null;
}

export interface DutyCalculationRequest {
  hs_code?: string | null;
  assessed_value: string;
  customs_duty_pct?: string | null;
  additional_customs_duty_pct?: string | null;
  regulatory_duty_pct?: string;
  federal_excise_duty_pct?: string;
  sales_tax_pct?: string;
  value_addition_tax_pct?: string;
  advance_income_tax_pct?: string;
}

export interface DutyCalculationResponse {
  hs_code?: string | null;
  breakdown: Record<string, string>;
  formula_steps: string[];
  rate_source?: string;
  tariff_year?: string | null;
  source_page?: number | null;
}

export interface EvidenceResult {
  child_evidence_text: string;
  parent_evidence_text: string;
  source_document: string;
  source_path: string;
  source_url: string | null;
  sro_number: string | null;
  page_number: number | null;
  section: string | null;
  issuing_authority: string | null;
  effective_date: string | null;
  legal_cutoff_date: string | null;
  validation_status: string;
  rule_data_version: string;
  cross_encoder_score: number;
  source_kind?: string;
  source_kind_label?: string;
  is_official?: boolean;
  currency_status?: string | null;
}

export interface EvidenceSearchResponse {
  status: "ok" | "evidence_not_found";
  query: string;
  normalized_query: string;
  result_count: number;
  embedding_model: string;
  reranker_model: string;
  vector_index_version: string;
  retrieval_mode: string;
  degraded_mode: boolean;
  retrieval_ms: number;
  results: EvidenceResult[];
}

export interface ShipmentSearchResponse {
  status: "ok" | "no_shipments_indexed";
  retrieval_mode: string;
  query: string;
  result_count: number;
  results: Array<{
    workflow_id: string;
    score: number;
    summary: string;
  }>;
}

export interface TrackedDocument {
  id: string;
  name: string;
  role: "commercial_invoice" | "packing_list" | "supporting_document";
  sizeBytes: number;
  uploadedAt: string;
  status: string;
  pageCount?: number;
  characterCount?: number;
  complianceStatus?: ComplianceStatus;
}

export interface ChatSource {
  source_kind: string;
  display_name?: string;
  document_type?: string;
  document_name?: string;
  page_number?: number;
  snippet?: string;
  document_id?: string;
  audit_revision_number?: number;
  status?: string;
  source_document?: string;
  evidence_status?: string;
  source_type?: string;
}

export interface GuidanceRequest {
  conversation_id?: string | null;
  product: string;
  pct_code: string;
  destination: string;
  planned_shipment_date?: string | null;
  question?: string;
}

export type EvidenceClass =
  | "direct_evidence"
  | "indirect_support"
  | "configured_rule_only"
  | "evidence_unavailable"
  | "conflicting_evidence";

export interface GuidanceCitation extends ChatSource {
  source_kind_label?: string;
  is_official?: boolean;
  issuing_authority?: string | null;
  section?: string | null;
  sro_number?: string | null;
  source_url?: string | null;
  referenced_official_source?: string | null;
}

export interface DocumentGuidanceSchema {
  document_type: string;
  display_name: string;
  requirement: string;
  reason: string;
  evidence_status: string;
  evidence_class: EvidenceClass;
  summary: string;
  preparation_status: string;
  rule_sources: string[];
  citations: GuidanceCitation[];
}

export interface ConversationMessage {
  id: string;
  role: "user" | "assistant";
  text: string;
  sources?: unknown[] | null;
}

export interface ConversationResponse {
  id: string;
  shipment_id?: string | null;
  mode: string;
  messages: ConversationMessage[];
}

export interface SupportedProduct {
  pct_code: string;
  display_pct_code: string;
  product_name: string;
  tariff_description: string;
  textile_category: string;
  tariff_source_page: number | null;
}

export interface SupportedProductsResponse {
  products: SupportedProduct[];
}

export interface RegulatoryChatRequest {
  question: string;
  conversation_id?: string | null;
  pct_code?: string | null;
  destination?: string | null;
  source_document?: string | null;
  top_k?: number;
}

export interface RegulatoryCitation {
  title: string;
  source_kind: string;
  source_kind_label: string;
  is_official: boolean;
  issuing_authority?: string | null;
  page_number?: number | null;
  section?: string | null;
  publication_date?: string | null;
  effective_date?: string | null;
  corpus_snapshot_date?: string | null;
  accepted_passage: string;
  evidence_status: string;
  source_url?: string | null;
  sro_number?: string | null;
  referenced_official_source?: string | null;
}

export interface ChecklistDocument {
  display_name: string;
  requirement: "required" | "conditional";
  condition?: string | null;
}

export interface ProductCandidate {
  pct_code: string;
  product_name: string;
}

export interface RegulatoryChatResponse {
  conversation_id: string;
  message_id: string;
  mode: string;
  answer: string;
  intent: string;
  evidence_status: string;
  evidence_scope: string;
  answer_mode: string;
  required_documents: ChecklistDocument[];
  conditional_documents: ChecklistDocument[];
  product_candidates: ProductCandidate[];
  interpreted_as: Record<string, string>;
  resolved_product?: string | null;
  resolved_pct_code?: string | null;
  destination?: string | null;
  sources: RegulatoryCitation[];
  limitations: string[];
  supported_compliance_scope: string[];
  informational_only: boolean;
  suggested_questions: string[];
}

export interface GuidanceResponse {
  conversation_id: string;
  message_id: string;
  mode: string;
  supported_scope: boolean;
  pct_code?: string | null;
  product?: string | null;
  destination?: string | null;
  planned_shipment_date?: string | null;
  documents: DocumentGuidanceSchema[];
  limitations: string[];
  answer?: string | null;
}

// --- General Customs Assistant (services/customs_chat) -------------------
//
// Deliberately a smaller, separate contract from RegulatoryChatResponse
// above (see backend/app/schemas/customs_chat.py) - this is the general
// Pakistan customs chatbot, not the textile-only regulatory assistant.

export type ChatRing = "GROUNDED" | "GENERAL" | "OUT_OF_SCOPE" | "REFUSAL";
export type EvidenceBand = "STRONG" | "WEAK" | "NONE" | "not_applicable";
export type ChatConfidence = "high" | "medium" | "low";

export interface ChatSourceSchema {
  document: string;
  reference?: string | null;
  source_kind: string;
  kind_label: string;
  is_official: boolean;
  currency_status?: string | null;
  excerpt: string;
  url?: string | null;
}

export interface ChatChecklistDocument {
  display_name: string;
  requirement: string;
  condition?: string | null;
}

export interface ChatChecklistTool {
  pct_code: string;
  product: string;
  destination: string;
  required_documents: ChatChecklistDocument[];
  conditional_documents: ChatChecklistDocument[];
}

export interface ChatTariffLookup {
  query_code: string;
  matched: boolean;
  exact: boolean;
  hs_code?: string | null;
  description?: string | null;
  customs_duty_pct?: number | null;
  source_page?: number | null;
  tariff_year?: string | null;
  needs_review: boolean;
  candidates: string[];
  cascading_tax_breakdown?: Record<string, string> | null;
}

export interface ChatMessageRequest {
  message: string;
  conversation_id?: string | null;
  shipment_id?: string | null;
  stream?: boolean;
}

export interface ChatMessageResponse {
  conversation_id: string;
  message_id: string;
  answer: string;
  mode: ChatRing;
  evidence_band: EvidenceBand;
  scope_intent: string;
  sources: ChatSourceSchema[];
  confidence: ChatConfidence;
  follow_ups: string[];
  disclaimer?: string | null;
  latency_ms: number;
  checklist_tool?: ChatChecklistTool | null;
  tariff_lookup?: ChatTariffLookup | null;
}

export interface ChatConversationTurn {
  id: string;
  role: "user" | "assistant";
  content: string;
  mode?: string | null;
  evidence_band?: string | null;
  sources: ChatSourceSchema[];
}

export interface ChatConversationHistory {
  id: string;
  shipment_id?: string | null;
  turns: ChatConversationTurn[];
}

export interface ChatCoverageResponse {
  indexed_documents: string[];
  document_types: string[];
  trade_directions_covered: string[];
  known_gaps: string[];
  corpus_snapshot_date?: string | null;
}

/** Parsed contents of one SSE frame from POST /api/v1/customs-chat/messages. */
export interface ChatStreamEvent {
  event: "stage" | "meta" | "token" | "sources" | "tool_result" | "done" | "error";
  data: Record<string, unknown>;
}

export interface DemoSampleDescriptor {
  key: string;
  title: string;
  summary: string;
  expected_outcome: string;
  shipment_date: string;
  supporting_document_types: string[];
}

export interface DemoSampleListResponse {
  samples: DemoSampleDescriptor[];
}

export interface LoadedDemoSupportingDocument {
  document_type: string;
  document: DocumentUploadResponse;
}

export interface DemoSampleLoadResponse {
  sample: DemoSampleDescriptor;
  commercial_invoice: DocumentUploadResponse;
  packing_list: DocumentUploadResponse;
  supporting_documents: LoadedDemoSupportingDocument[];
  shipment_date: string;
}
