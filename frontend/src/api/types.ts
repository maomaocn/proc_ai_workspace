export type Role = "EMPLOYEE" | "APPROVER" | "PROCUREMENT" | "ADMIN" | "TECH_ADMIN" | "SUPER_ADMIN"

export interface Department {
  id: string
  name: string
}

export interface User {
  account_type?: 'employee' | 'admin' | 'super_admin'
  nickname?: string
  permissions?: string[]
  version?: number
  can_manage_knowledge_categories?: boolean
  id: string
  username: string
  department: Department
  roles: Role[]
  is_active: boolean
  created_at: string
}

export interface LoginResponse {
  access_token: string
  token_type: "bearer"
  expires_at: string
  user: User
}

export interface PasswordResetRequest {
  id: string; user_id: string | null; username: string; status: string; expires_at: string
  created_at: string; review_comment: string | null; reviewer_id: string | null
}

export interface Page<T> {
  items: T[]
  page: number
  page_size: number
  total: number
}

export interface ChatSession {
  sort_position?: number
  knowledge_category_id?: string | null
  knowledge_collection_ids?: string[]
  id: string
  owner_id: string
  title: string
  archived_at: string | null
  created_at: string
  updated_at: string
}
export type ChatSessionMove = "UP" | "DOWN" | "TOP" | "BOTTOM"

export interface PurchaseIntent {
  category: string | null
  item_description: string | null
  quantity: number | null
  unit_price_limit: string | null
  total_budget: string | null
  max_delivery_workdays?: number | null
  purpose: string | null
  priority: "LOW" | "NORMAL" | "HIGH"
  notes: string | null
}

export interface IntentParseResult {
  intent: PurchaseIntent
  missing_fields: string[]
  follow_up_question: string | null
  requires_confirmation: boolean
  source: "MOCK" | "OPENAI_COMPATIBLE" | "OLLAMA"
}

export interface ProgressPurchase {
  id: string; title: string; category: string; quantity: number; total_budget: string; created_at: string
}
export interface ProgressReport extends ProgressPurchase {
  status: string; status_note: string; version: number; updated_at: string
  tasks: { id: string; stage: number; status: string; assignee_name: string; comment: string | null; decided_at: string | null; updated_at: string }[]
}
export interface ProgressReminder {
  task_id: string; purchase_request_id: string; version: number; recipient_id: string
  recipient_name: string; title: string; content: string
}
export interface ProcurementProgress {
  phase: 'SELECT' | 'REPORT'; selection?: Page<ProgressPurchase>; source_message_id?: string
  reports?: ProgressReport[]; reminders?: ProgressReminder[]; queried_at?: string
  reminder_decision?: 'SEND' | 'SKIP' | null
  selected_requests?: ProgressPurchase[]; selection_confirmed_at?: string
}
export interface InAppNotification {
  id: string; task_id: string; title: string; content: string; created_at: string; read_at: string | null
  kind: 'APPROVAL_REMINDER' | 'APPROVAL_PENDING' | 'APPROVAL_RESULT' | 'PROCUREMENT_HANDOFF'
  request_id: string
}

export interface ChatMessage {
  id: string
  session_id: string
  sender: "USER" | "ASSISTANT"
  content: string
  status: "COMPLETED" | "FAILED" | "CONFIRMED"
  run_id: string | null
  payload_json: (Partial<IntentParseResult> & {
    kind?: 'PROCUREMENT_PROGRESS'
    progress?: ProcurementProgress
    knowledge_result?: KnowledgeSearchResponse
    knowledge_scope?: { category_id: string | null; collection_ids: string[] }
    confirmed_intent?: PurchaseIntent
    confirmed_at?: string
    purchase_request_id?: string
  }) | null
  created_at: string
}

export interface ChatTurn {
  run_id: string
  user_message: ChatMessage
  assistant_message: ChatMessage
  source_message?: ChatMessage | null
  parse_result: IntentParseResult | null
}

export type ChatProcurement = Pick<Procurement, "id" | "status" | "version" | "updated_at">

export interface ApiErrorBody {
  error?: {
    code?: string
    message?: string
    request_id?: string
    details?: Record<string, unknown>
  }
}

export type KnowledgePermission = "READ" | "WRITE" | "ADMIN"
export type DocumentStatus = "PENDING" | "INDEXING" | "READY" | "FAILED" | "DELETED"

export interface KnowledgeCollection {
  id: string
  name: string
  visibility: "PRIVATE" | "INTERNAL" | "PUBLIC"
  created_by?: string
  creator_name?: string
  description?: string
  category_id?: string
  category_path?: string[]
  publication_status?: "NONE" | "PENDING" | "APPROVED" | "REJECTED"
  latest_publication_id?: string | null
  ever_public?: boolean
  is_shared?: boolean
  pending_change_action?: KnowledgeChangeAction | null
  pending_change_id?: string | null
  effective_permission: KnowledgePermission
  document_count: number
  created_at: string
  updated_at: string
}

export interface KnowledgeCategory {
  id: string; name: string; parent_id: string | null; created_by: string | null; is_system: boolean
}
export interface KnowledgePublication {
  id: string; collection_id: string; collection_name: string; applicant_id: string; applicant_name: string
  status: "PENDING" | "APPROVED" | "REJECTED" | "WITHDRAWN"; reason: string
  snapshot: { name: string; description: string; category_path: string[]; documents: { id: string; filename: string; sha256: string; index_version: number }[] }
  review_comment: string | null; reviewer_id: string | null; reviewed_at: string | null; created_at: string
}

export type KnowledgeChangeAction = "DELETE_COLLECTION" | "DELETE_DOCUMENT" | "WITHDRAW_PUBLICATION"
export interface KnowledgeChangeRequest {
  id: string; collection_id: string; document_id: string | null; collection_name: string
  action: KnowledgeChangeAction; applicant_id: string; applicant_name: string
  approver_id: string; approver_name: string; status: "PENDING" | "APPROVED" | "REJECTED"
  reason: string; snapshot: { name: string; category_path: string[]; documents: { id: string; filename: string; index_version: number }[] }
  review_comment: string | null; reviewed_at: string | null; created_at: string
}

export interface UploaderSummary {
  id: string
  username: string
}

export type SplitMode = "recursive" | "fixed" | "overlap" | "paragraph" | "semantic" | "legacy"

export interface IndexSettings {
  split_mode: SplitMode
  chunk_size: number
  chunk_overlap: number
  semantic_threshold: number
}

export interface KnowledgeConfiguration {
  model_provider: string
  chat_model: string
  embedding_provider: string
  embedding_model: string
  default_index_settings: IndexSettings
  max_upload_files: number
  max_file_bytes: number
  max_batch_bytes: number
  split_modes: SplitMode[]
}

export interface BatchUploadResponse {
  accepted: number
  rejected: number
  items: { filename: string; document: KnowledgeDocument | null; error_code: string | null; message: string | null }[]
}

export interface KnowledgeDocument {
  id: string
  collection_id: string
  filename: string
  sha256: string
  mime_type: string
  size_bytes: number
  status: DocumentStatus
  uploaded_by: string
  uploader: UploaderSummary
  index_version: number
  error_code: string | null
  chunk_count: number
  index_settings: IndexSettings
  index_stage: string
  index_progress: number
  index_stats: Record<string, unknown>
  embedding_profile: string | null
  requires_reindex: boolean
  created_at: string
  updated_at: string
}

export type KnowledgeProgress = Pick<KnowledgeDocument,
  "id" | "status" | "index_version" | "index_stage" | "index_progress" | "index_stats" |
  "error_code" | "embedding_profile" | "requires_reindex" | "updated_at"
>

export interface KnowledgeProgressSnapshot {
  collection_id: string
  documents: KnowledgeProgress[]
}

export interface KnowledgeChunk {
  id: string
  chunk_index: number
  content: string
  page_number: number | null
}

export interface KnowledgeDocumentDetail extends KnowledgeDocument {
  effective_permission?: KnowledgePermission
  collection_locked?: boolean
  chunks: KnowledgeChunk[]
}

export interface KnowledgePageText {
  page_number: number
  index_version: number
  source: "PDF" | "OCR"
  original_text: string
  reviewed_text: string | null
  reviewed_at: string | null
}

export interface KnowledgeDocumentGuide {
  document_id: string
  filename: string
  index_version: number
  mode: "HEADINGS" | "EXCERPTS"
  overview: string
  entries: {
    title: string
    level: number
    page_number: number | null
    chunk_id: string
    chunk_index: number
    excerpt: string
  }[]
  total_entries: number
  truncated: boolean
  source: "INDEXED_TEXT"
}

export interface SearchHit {
  collection_id?: string | null
  document_id: string
  filename: string
  chunk_id: string
  page_number: number | null
  snippet: string
  score: number
  excerpt_start?: number | null
  excerpt_end?: number | null
}

export interface KnowledgeSearchResponse {
  hits: SearchHit[]
  answer: string
  source: "MOCK" | "OLLAMA"
  has_sufficient_evidence: boolean
}

export interface InventoryItem {
  id: string
  sku: string
  category: string
  model: string
  available_qty: number
  reference_price: string
  active: boolean
  created_at: string
  updated_at: string
}

export interface Supplier {
  credit_code?: string | null
  profile?: Partial<SupplierProfile>
  id: string
  name: string
  active: boolean
  demo_data: boolean
  background?: SupplierBackground | null
  created_at: string
  updated_at: string
}

export type QuoteSource = "DEMO" | "WEB_PUBLIC" | "MANUAL_CONFIRMED"
export const quoteSourceLabels: Record<QuoteSource, string> = { DEMO: "DEMO 演示报价", WEB_PUBLIC: "网页标价（已核对）", MANUAL_CONFIRMED: "人工确认报价" }
export interface ResearchOptions { market_query?: string; market_urls?: string[]; supplier_names?: string[] }
export interface SupplierQuote {
  id: string
  supplier_id: string
  inventory_item_id: string
  unit_price: string
  currency: "CNY"
  quoted_at: string
  source_type: QuoteSource
  evidence?: { source_url?: string; source_reference?: string; specification?: string; terms?: string; verification?: string; confirmed_at?: string } | null
  valid_until?: string | null
  supplier: Pick<Supplier, "id" | "name" | "active" | "demo_data">
  inventory_item: Pick<InventoryItem, "id" | "sku" | "category" | "model" | "available_qty" | "reference_price" | "active">
  created_at: string
}

export type PurchaseStatus = "DRAFT" | "SUBMITTED" | "PENDING_APPROVAL" | "APPROVED" | "REJECTED" | "ORDERED" | "RECEIVED" | "CLOSED" | "CANCELLED" | "VOID_PENDING" | "VOIDED"
export type ApprovalTaskStatus = "WAITING" | "PENDING" | "APPROVED" | "REJECTED" | "SKIPPED"

export interface ProcurementDraftInput {
  title: string
  category: string
  item_description: string
  quantity: number
  unit_price_limit: string
  total_budget?: string
  max_delivery_workdays?: number | null
  purpose: string
  priority: "LOW" | "NORMAL" | "HIGH"
  notes: string | null
}

export interface PurchaseCandidate {
  id: string
  request_id: string
  item_id: string
  supplier_id: string
  quantity: number
  unit_price: string
  total_price: string
  source_quote_id: string
  item: Pick<InventoryItem, "id" | "sku" | "category" | "model" | "available_qty" | "reference_price" | "active">
  supplier: Pick<Supplier, "id" | "name" | "active" | "demo_data">
  source_quote: SupplierQuote
  stock_sufficient: boolean
  within_unit_limit: boolean
  within_total_budget: boolean
}

export interface Procurement {
  id: string
  requester_id: string
  requester: { id: string; username: string }
  title: string
  category: string
  item_description: string
  quantity: number
  unit_price_limit: string
  total_budget: string
  max_delivery_workdays?: number | null
  purpose: string
  priority: "LOW" | "NORMAL" | "HIGH"
  notes: string | null
  status: PurchaseStatus
  version: number
  linked_run_id: string | null
  candidates?: PurchaseCandidate[]
  copy_count?: number
  approval_tasks?: ApprovalTask[]
  previous_approval_tasks?: ApprovalTask[]
  void_reason?: string | null
  workflow_run?: WorkflowRun | null
  audit_events?: AuditEvent[]
  submitted_report?: ProcurementReport | null
  created_at: string
  updated_at: string
}

export type FulfillmentStatus = "ORDERED" | "RECEIVED" | "CLOSED"

export interface FulfillmentTransitionResult {
  request_id: string
  previous_status: PurchaseStatus
  purchase_status: FulfillmentStatus
  version: number
  audit_event_id: string
  source: "DEMO"
  idempotent_replay: boolean
}

export interface ApprovalUser {
  id: string
  username: string
}

export interface ApprovalDecision {
  id: string
  task_id: string
  actor_id: string
  actor: ApprovalUser
  action: "APPROVE" | "REJECT"
  comment: string | null
  idempotency_key: string
  created_at: string
}

export interface ApprovalTask {
  id: string
  request_id: string
  workflow_run_id?: string | null
  kind?: 'PURCHASE' | 'VOID'
  stage: number
  approver_role: string
  assignee_id: string
  assignee: ApprovalUser
  status: ApprovalTaskStatus
  decision_comment: string | null
  decided_at: string | null
  created_at: string
  updated_at: string
  decisions: ApprovalDecision[]
}

export interface ApprovalInboxItem {
  task: ApprovalTask
  request_title: string
  requester_username: string
  total_budget: string
  purchase_status: PurchaseStatus
  submitted_at: string
}

export interface ApprovalCandidate {
  id: string
  sku: string
  model: string
  supplier_name: string
  quantity: number
  unit_price: string
  total_price: string
  source_type: QuoteSource
}

export interface ApprovalPurchase {
  id: string
  requester_id: string
  requester: ApprovalUser
  title: string
  category: string
  item_description: string
  quantity: number
  unit_price_limit: string
  total_budget: string
  max_delivery_workdays?: number | null
  purpose: string
  priority: "LOW" | "NORMAL" | "HIGH"
  notes: string | null
  status: PurchaseStatus
  version: number
  linked_run_id: string | null
  candidates: ApprovalCandidate[]
  submitted_report?: ProcurementReport | null
  created_at: string
  updated_at: string
}

export interface ApprovalTaskDetail {
  task: ApprovalTask
  procurement: ApprovalPurchase
  approval_chain: ApprovalTask[]
  void_reason?: string | null
  historical?: boolean
}

export interface ApprovalPreviewStage {
  stage: number
  approver_role: string
  assignee_id: string
  assignee_username: string
  assignee_department: string
}

export interface ApprovalPreview {
  request_id: string
  total_budget: string
  stages: ApprovalPreviewStage[]
}

export interface WorkflowRun {
  id: string
  request_id: string
  graph_thread_id: string
  status: string
  started_at: string
  finished_at: string | null
  error_code: string | null
  model_provider: string
  checkpoint?: Record<string, unknown> | null
}

export type AgentRunType = "WORKFLOW" | "HARNESS" | "CHAT" | "ANALYSIS"

export const analysisAgents = ["requirements_agent", "supplier_agent", "price_agent", "risk_agent", "report_agent"] as const
export type AnalysisAgent = typeof analysisAgents[number]
export const analysisAgentLabels: Record<AnalysisAgent, string> = {
  requirements_agent: "需求分析 Agent", supplier_agent: "供应商背景调查 Agent",
  price_agent: "价格分析 Agent", risk_agent: "风险评估 Agent", report_agent: "报告生成 Agent",
}
export const analysisErrorLabels: Record<string, string> = {
  ANALYSIS_INVALID_OUTPUT: "模型返回的结论未通过格式或证据校验",
  ANALYSIS_TIMEOUT: "本阶段处理超时",
  ANALYSIS_PROVIDER_UNAVAILABLE: "暂时无法连接本地模型",
  ANALYSIS_AGENT_FAILED: "分析阶段执行失败",
  ANALYSIS_STALE: "采购需求、报价或资料已更新",
  FORBIDDEN: "采购分析访问权限已失效",
}
export interface AgentAssessment {
  summary: string
  findings: string[]
  concerns: string[]
  evidence_ids: string[]
  risk_level: "LOW" | "MEDIUM" | "HIGH" | "UNKNOWN"
  recommended_candidate_id: string | null
}
export interface ReportCandidate {
  ineligible_reason?: string
  delivery_workdays?: number | null
  id: string; supplier_id: string; supplier: string; model: string; sku: string; quantity: number
  unit_price: string; total_price: string; budget_difference: string; reference_difference: string
  stock: number; eligible: boolean; source: string; quoted_at: string; source_type: QuoteSource
  valid_until?: string | null
}
export interface MarketPrice {
  id: string; product_name: string; specification: string; sku: string; seller: string; unit_price: string
  currency: string; price_kind: string; verification: string; source_url: string; observed_at: string
  comparison_status: string; page_title: string; conditions: Record<string, unknown>
}
export interface ReportRiskReview {
  level: AgentAssessment["risk_level"]
  basis: { detail: string; evidence_ids: string[] }
  items: { level: AgentAssessment["risk_level"]; title: string; detail: string; evidence_ids: string[] }[]
}
export interface KnowledgePriceConfirmation {
  source_id: string
  unit_price: string
  confirmed_by: string
  confirmed_at: string
}
export interface KnowledgePriceReview {
  supplier: string
  supplier_id?: string
  quotes: { source_id: string; unit_price: string }[]
  confirmation?: KnowledgePriceConfirmation
}
export interface ProcurementReport {
  analysis_id: string; request_id: string; report_version: number; source_version: number
  provider: string; model: string; generated_at: string; summary: string; sha256: string
  risk_level: AgentAssessment["risk_level"]; recommended_candidate_id: string | null
  risk_review?: ReportRiskReview
  agents: Record<AnalysisAgent, AgentAssessment>
  facts: {
    approval_basis?: "KNOWLEDGE"
    approval_quote_count?: number
    supplier_review?: SupplierReview
    knowledge_price_conflicts?: KnowledgePriceReview[]
    confirmed_knowledge_prices?: KnowledgePriceReview[]
    knowledge_quotes?: {
      supplier: string; shortlisted: boolean; quantity: string; stock: string | null
      unit_price: string; total_price: string; budget_difference: string
      delivery_workdays?: string | null; source: string; evidence_ids: string[]
      price_confirmation?: KnowledgePriceConfirmation; price_score?: string | null; price_only?: boolean
    }[]
    research_mode?: "ONLINE" | "OFFLINE_DEMO"
    market_prices?: MarketPrice[]
    online_research?: Record<string, { status: string; results: { query: string; company_name?: string; status: string; provider: string; errors: { step: string; code: string; url?: string }[] }[] }>
    requirement: Record<string, string | number>; candidates: ReportCandidate[]
    suppliers: { id: string; name: string; missing_fields: string[]; verification: string; stale: boolean }[]
    warnings: string[]; blockers: string[]
    sources: Record<string, { kind: string; reference?: string; filename?: string; document_id?: string; chunk_id?: string; page_number?: number; excerpt_start?: number | null; excerpt_end?: number | null; observed_at?: string; url?: string; verification?: string; authority?: string; excerpt?: string; entity_match?: string; supplier_name?: string; page_review_id?: string }>
  }
}
export interface ProcurementAnalysis {
  live_progress?: { agent?: AnalysisAgent | "QUEUED"; phase?: string; preview?: string; received_chars?: number; updated_at?: string }
  id: string; request_id: string; run_id: string; source_version: number; report_version: number
  status: "PENDING" | "RUNNING" | "READY" | "FAILED"; current_agent: AnalysisAgent | "QUEUED" | "COMPLETED"
  outputs: Partial<Record<AnalysisAgent, AgentAssessment>>; report: ProcurementReport | null
  error_code: string | null; created_at: string; updated_at: string; finished_at: string | null
  recovery_attempts?: number; max_auto_retries?: number; retry_at?: string | null
}

export interface SupplierReview {
  review_workflow_version?: number
  selection_basis?: 'KNOWLEDGE'
  version: string; rules: string; document_count: number; chunk_count: number
  supplier_count: number; shortlisted_count: number; target_count: number
  note: string; warnings: string[]; scan_status: string
  knowledge_match_count?: number
  shortlist_ids: string[]; alternate_ids?: string[]; weights: Record<string, number>
  ranking: {
    id: string; name: string; rank: number; shortlisted: boolean; total_score: string
    comparison_status: string; executable: boolean; coverage: number
    confirmation_status?: 'PENDING' | 'CONFIRMED' | 'CONFLICT' | 'REJECTED'; linked_supplier_id?: string | null
    categories?: string[]; category_mismatch?: boolean; pending_document_match?: boolean
    knowledge_rank?: number; knowledge_score?: string; knowledge_scores?: Record<string, string | null>
    candidate_ids?: string[]
    facts?: Record<string, { value: string; source_id: string; excerpt?: string }>
    document_facts?: Record<string, { value: string; source_id: string; excerpt?: string }>
    selection_reason: string; reasons: string[]; evidence_ids: string[]
    criteria: { key: string; label: string; weight: number; score: string | null; basis: string; evidence_ids: string[] }[]
  }[]
}

export interface SupplierProfile {
  name: string; credit_code: string | null; contact: string; phone: string; email: string
  address: string; categories: string[]; notes: string
}
export interface SupplierDossier {
  id: string; extraction_id: string; document_id: string; collection_id: string; filename: string
  source_index_version: number; status: 'PENDING' | 'CONFIRMED' | 'REJECTED' | 'STALE'; version: number
  proposed: SupplierProfile & { facts: Record<string, { value: string; excerpt: string; source_id: string }> }
  evidence: { source_id: string; document_id: string; chunk_id: string; filename: string; page_number: number | null; excerpt: string }[]
  demo_data: boolean; supplier_id: string | null; supplier_name: string | null; quote_id: string | null
  reviewed_profile: SupplierProfile | null; reviewed_by: string | null; reviewed_at: string | null
  review_comment: string | null; created_at: string; updated_at: string
}
export interface SupplierExtraction {
  id: string; document_id: string; source_index_version: number
  status: 'PENDING' | 'RUNNING' | 'READY' | 'FAILED' | 'STALE'
  provider: string | null; model: string | null; warnings: string[]; error_code: string | null
  finished_at: string | null; drafts: SupplierDossier[]
}
export interface SupplierDossierConfirmation {
  version: number; action: 'LINK' | 'CREATE'; supplier_id: string | null; profile: SupplierProfile
  demo_data: boolean; confirmed_identity: boolean; review_comment: string
  quote: { inventory_item_id: string; unit_price: string; currency: 'CNY'; specification: string
    available_qty: number
    terms: string; quoted_at: string; valid_until: string | null; confirmed: boolean } | null
}

export interface SupplierBackground {
  registration: string | null; qualifications: string | null; performance: string | null; legal_risks: string | null
  operating_status?: string | null
  source_reference: string; checked_at: string; manually_verified: boolean; recorded_by?: string
}

export interface AgentRunSummary {
  id: string
  user_id: string
  username: string
  request_id: string | null
  graph_thread_id: string | null
  run_type: AgentRunType
  status: string
  started_at: string
  finished_at: string | null
  duration_ms: number | null
  error_code: string | null
  model_provider: string
  max_steps: number
  total_timeout_ms: number
  step_count: number
  tool_call_count: number
  retry_count: number
}

export interface AgentStep {
  id: string
  run_id: string
  step_index: number
  node_name: string
  tool_name: string | null
  status: string
  duration_ms: number | null
  input_summary: string | null
  output_summary: string | null
  error_code: string | null
  started_at: string
  finished_at: string | null
}

export interface AgentEvent {
  id: number
  event: string
  data: {
    run_id: string
    seq: number
    timestamp: string
    node?: string
    text_delta?: string
    tool_name?: string
    status?: string
    error_code?: string
    request_id?: string
  }
}

export interface AgentRunDetail extends AgentRunSummary {
  steps: AgentStep[]
}

export interface WorkflowRunDetail {
  run: AgentRunSummary
  business_number: string | null
  nodes: AgentStep[]
  edges: Array<{ source: string; target: string }>
}

export interface MCPServer {
  id: string
  name: string
  version: string | null
  transport: string
  config_ref: string
  enabled: boolean
  health_status: "UNKNOWN" | "HEALTHY" | "UNHEALTHY"
  last_checked_at: string | null
  tool_count: number
  error_code: string | null
}

export interface MCPTool {
  id: string
  server_name: string
  external_name: string
  description: string
  input_schema: Record<string, unknown>
  output_schema: Record<string, unknown>
  allowed_roles: Role[]
  read_only: boolean
  enabled: boolean
  timeout_ms: number
  max_calls_per_run: number
}

export interface MCPToolTestResult {
  run: AgentRunSummary
  output: Record<string, unknown>
  source: string
}

export interface AuditEvent {
  id: string
  actor_id: string | null
  action: string
  resource_type: string
  resource_id: string
  before_json: Record<string, unknown> | null
  after_json: Record<string, unknown> | null
  request_id: string
  created_at: string
}

export interface ProcurementSubmission {
  request_id: string
  purchase_status: PurchaseStatus
  version: number
  run: WorkflowRun
  approval_tasks: ApprovalTask[]
}

export interface ApprovalDecisionResult {
  task_id: string
  task_status: ApprovalTaskStatus
  purchase_status: PurchaseStatus
  decision_id: string
  workflow_run_id: string
  next_task_id: string | null
  idempotent_replay: boolean
}

export interface ApprovalRule {
  department_id?: string | null
  department_name?: string | null
  assignee_id?: string | null
  assignee_username?: string | null
  id: string
  min_amount: string
  max_amount: string | null
  stage: number
  approver_role: "APPROVER"
  active: boolean
  created_at: string
  updated_at: string
}

export interface ProcurementPlan {
  procurement: Procurement & { candidates: PurchaseCandidate[] }
  policy: KnowledgeSearchResponse
  tool_calls: Array<{
    name: string
    duration_ms: number
    source: "DATABASE" | "MOCK_RAG"
    item_count: number
  }>
  source: "DEMO"
}
