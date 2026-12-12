import { readSse } from "./sse"
import type { SseEvent } from "./sse"
import { accessToken } from '../auth/session'
import type { SupplierDossier, SupplierExtraction, SupplierDossierConfirmation } from './types'

import type {
  ApprovalDecisionResult,
  ApprovalInboxItem,
  ApprovalPreview,
  ApprovalRule,
  ApprovalTaskDetail,
  AgentRunDetail,
  AgentEvent,
  AgentRunSummary,
  ApiErrorBody,
  ChatMessage,
  ChatProcurement,
  ChatSession,
  ChatSessionMove,
  ChatTurn,
  ProgressPurchase,
  InAppNotification,
  KnowledgeCollection,
  KnowledgeCategory,
  KnowledgePublication,
  KnowledgeChangeAction,
  KnowledgeChangeRequest,
  KnowledgeConfiguration,
  IndexSettings,
  BatchUploadResponse,
  KnowledgeDocument,
  KnowledgeDocumentDetail,
  KnowledgeDocumentGuide,
  KnowledgePageText,
  KnowledgeSearchResponse,
  FulfillmentStatus,
  FulfillmentTransitionResult,
  InventoryItem,
  LoginResponse,
  MCPServer,
  MCPTool,
  MCPToolTestResult,
  Page,
  Procurement,
  ProcurementAnalysis,
  SupplierBackground,
  ResearchOptions,
  QuoteSource,
  ProcurementDraftInput,
  ProcurementPlan,
  ProcurementSubmission,
  PurchaseIntent,
  Supplier,
  SupplierQuote,
  User,
  PasswordResetRequest,
  WorkflowRunDetail,
} from "./types"

const apiRoot = `${import.meta.env.VITE_API_BASE_URL || "/api"}/api/v1`

export class ApiError extends Error {
  constructor(
    message: string,
    public readonly status: number,
    public readonly code: string,
    public readonly requestId?: string,
  ) {
    super(message)
  }
}

const token = accessToken

export async function apiRequest<T>(path: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers)
  headers.set("Accept", "application/json")
  if (options.body && !(options.body instanceof FormData)) headers.set("Content-Type", "application/json")
  const accessToken = path.startsWith('/auth/') ? sessionStorage.getItem('access_token') : await token()
  if (accessToken) headers.set("Authorization", `Bearer ${accessToken}`)

  const response = await fetch(`${apiRoot}${path}`, { ...options, headers })
  if (!response.ok) {
    if (!path.startsWith('/auth/')) {
      if (response.status === 403) window.dispatchEvent(new Event('access-permissions-changed'))
      if (response.status === 401) window.dispatchEvent(new Event('access-session-invalid'))
    }
    let body: ApiErrorBody = {}
    try {
      body = await response.json() as ApiErrorBody
    } catch {
      // Preserve a stable fallback for non-JSON proxy failures.
    }
    throw new ApiError(
      body.error?.message || `请求失败（HTTP ${response.status}）`,
      response.status,
      body.error?.code || "HTTP_ERROR",
      body.error?.request_id,
    )
  }
  if (response.status === 204) return undefined as T
  return await response.json() as T
}

const request = apiRequest

async function knowledgeBlob(path: string, signal: AbortSignal, errorMessage: string): Promise<Blob> {
  const headers = new Headers()
  const accessToken = await token()
  if (accessToken) headers.set("Authorization", `Bearer ${accessToken}`)
  const response = await fetch(`${apiRoot}${path}`, {
    headers, signal, cache: "no-store",
  })
  if (!response.ok) {
    const body = await response.json().catch(() => ({})) as ApiErrorBody
    throw new ApiError(body.error?.message || errorMessage, response.status, body.error?.code || "HTTP_ERROR")
  }
  return response.blob()
}

async function requestAgentEvents(runId: string, lastEventId = 0): Promise<AgentEvent[]> {
  const headers = new Headers({ Accept: "text/event-stream" })
  const accessToken = await token()
  if (accessToken) headers.set("Authorization", `Bearer ${accessToken}`)
  if (lastEventId > 0) headers.set("Last-Event-ID", String(lastEventId))
  const response = await fetch(`${apiRoot}/agent-runs/${runId}/events`, { headers })
  if (!response.ok) {
    throw new ApiError(`运行事件读取失败（HTTP ${response.status}）`, response.status, "HTTP_ERROR")
  }
  const content = await response.text()
  return content.split("\n\n").flatMap((block) => {
    if (!block.trim()) return []
    const lines = block.split("\n")
    const event = lines.find(line => line.startsWith("event: "))?.slice(7) || "message"
    const rawData = lines.find(line => line.startsWith("data: "))?.slice(6)
    if (!rawData) return []
    const data = JSON.parse(rawData) as AgentEvent["data"]
    const rawId = lines.find(line => line.startsWith("id: "))?.slice(4)
    return [{ id: rawId ? Number(rawId) : data.seq, event, data }]
  })
}

export interface KnowledgeStreamOptions {
  signal: AbortSignal
  documentId?: string
  onEvent: (event: SseEvent) => void
  onOpen?: () => void
  onActivity?: () => void
}

async function requestKnowledgeEvents(collectionId: string, options: KnowledgeStreamOptions): Promise<void> {
  const query = options.documentId ? `?document_id=${encodeURIComponent(options.documentId)}` : ""
  await requestEvents(`/knowledge/collections/${encodeURIComponent(collectionId)}/events${query}`, options)
}

async function requestEvents(path: string, options: KnowledgeStreamOptions): Promise<void> {
  const headers = new Headers({ Accept: "text/event-stream" })
  const accessToken = await token()
  if (accessToken) headers.set("Authorization", `Bearer ${accessToken}`)
  const response = await fetch(`${apiRoot}${path}`, {
    headers, signal: options.signal,
  })
  if (!response.ok) throw new ApiError("进度连接暂不可用", response.status, "PROGRESS_UNAVAILABLE")
  if (!response.headers.get("Content-Type")?.includes("text/event-stream") || !response.body) {
    throw new Error("Invalid progress stream")
  }
  options.onOpen?.()
  await readSse(response.body, options.onEvent, options.onActivity)
}

async function requestReport(path: string): Promise<string> {
  const headers = new Headers()
  const accessToken = await token()
  if (accessToken) headers.set('Authorization', `Bearer ${accessToken}`)
  const params = new URLSearchParams({ app_origin: window.location.origin })
  const response = await fetch(`${apiRoot}${path}?${params}`, { headers, cache: 'no-store' })
  if (!response.ok) {
    const body = await response.json().catch(() => ({})) as ApiErrorBody
    throw new ApiError(body.error?.message || '报告下载失败，请检查访问权限', response.status, body.error?.code || 'REPORT_UNAVAILABLE', body.error?.request_id)
  }
  return await response.text()
}

export const api = {
  startAnalysis: (requestId: string, version: number, options?: ResearchOptions) => request<ProcurementAnalysis>(`/procurements/${requestId}/analyses`, { method: "POST", body: JSON.stringify({ version, ...options }) }),
  confirmKnowledgeQuote: (requestId: string, analysisId: string, version: number, supplierId: string, sourceId: string) =>
    request<ProcurementAnalysis>(`/procurements/${requestId}/analyses/${analysisId}/quote-confirmations`, {
      method: "POST",
      body: JSON.stringify({ version, supplier_id: supplierId, source_id: sourceId }),
    }),
  latestAnalysis: (requestId: string, signal?: AbortSignal) => request<ProcurementAnalysis | null>(`/procurements/${requestId}/analyses/latest`, { signal }),
  analysisEvents: (requestId: string, options: KnowledgeStreamOptions) => requestEvents(`/procurements/${requestId}/analyses/events`, options),
  analysisReport: (requestId: string, analysisId: string) => requestReport(`/procurements/${requestId}/analyses/${analysisId}/report`),
  approvalReport: (taskId: string) => requestReport(`/approvals/tasks/${taskId}/report`),
  knowledgeEvents: requestKnowledgeEvents,
  login: (username: string, password: string, remember = false) =>
    request<LoginResponse>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ username, password, remember }),
    }),
  me: () => request<User>("/auth/me"),
  logout: () => request<void>('/auth/logout', { method: 'POST' }),
  requestPasswordReset: (username: string) => request<{ message: string }>('/auth/forgot-password', { method: 'POST', body: JSON.stringify({ username }) }),
  resetPassword: (username: string, resetCode: string, newPassword: string) => request<{ message: string }>('/auth/reset-password', { method: 'POST', body: JSON.stringify({ username, reset_code: resetCode, new_password: newPassword }) }),
  passwordResetRequests: () => request<PasswordResetRequest[]>('/admin/password-reset-requests'),
  decidePasswordReset: (id: string, action: 'ISSUE' | 'REJECT', identityVerified: boolean, comment: string) => request<{ request: PasswordResetRequest; reset_code: string | null }>(`/admin/password-reset-requests/${id}/decision`, { method: 'POST', body: JSON.stringify({ action, identity_verified: identityVerified, comment }) }),
  users: (page = 1) => request<Page<User>>(`/admin/users?page=${page}&page_size=100`),
  setCategoryPermission: (userId: string, allowed: boolean) => request<User>(`/admin/users/${userId}/category-permission`, { method: 'PATCH', body: JSON.stringify({ allowed }) }),
  sessions: (page = 1) => request<Page<ChatSession>>(`/chat/sessions?page=${page}&page_size=100`),
  moveSessions: (sessionIds: string[], action: ChatSessionMove) => request<ChatSession[]>("/chat/sessions/reorder", { method: "POST", body: JSON.stringify({ session_ids: sessionIds, action }) }),
  deleteSessions: (sessionIds: string[]) => request<{ deleted_ids: string[] }>("/chat/sessions/batch-delete", { method: "POST", body: JSON.stringify({ session_ids: sessionIds }) }),
  createSession: (title = "新的采购对话") =>
    request<ChatSession>("/chat/sessions", {
      method: "POST",
      body: JSON.stringify({ title }),
    }),
  updateSession: (sessionId: string, payload: { title?: string; archived?: boolean; knowledge_category_id?: string | null; knowledge_collection_ids?: string[] }) =>
    request<ChatSession>(`/chat/sessions/${sessionId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  messages: (sessionId: string) =>
    request<Page<ChatMessage>>(`/chat/sessions/${sessionId}/messages?page=1&page_size=100`),
  sessionProcurements: (sessionId: string, signal?: AbortSignal) =>
    request<ChatProcurement[]>(`/chat/sessions/${sessionId}/procurements`, { signal }),
  sendMessage: (sessionId: string, content: string) =>
    request<ChatTurn>(`/chat/sessions/${sessionId}/messages`, {
      method: "POST",
      body: JSON.stringify({ content }),
    }),
  confirmIntent: (messageId: string, intent: PurchaseIntent) =>
    request<{ message: ChatMessage; confirmed_intent: PurchaseIntent; purchase_request_created: boolean; purchase_request_id: string }>(
      `/chat/messages/${messageId}/confirm-intent`,
      { method: "POST", body: JSON.stringify({ intent }) },
    ),
  progressCandidates: (messageId: string, page: number) => request<Page<ProgressPurchase>>(`/chat/messages/${messageId}/progress-candidates?page=${page}&page_size=10`),
  confirmProgress: (messageId: string, purchaseRequestIds: string[]) => request<ChatTurn>(`/chat/messages/${messageId}/confirm-progress`, { method: 'POST', body: JSON.stringify({ purchase_request_ids: purchaseRequestIds }) }),
  decideReminder: (messageId: string, action: 'SEND' | 'SKIP') => request<ChatMessage>(`/chat/messages/${messageId}/reminder-decision`, { method: 'POST', body: JSON.stringify({ action }) }),
  notifications: (page = 1, unreadOnly = false) => request<Page<InAppNotification>>(`/notifications?page=${page}&page_size=20&unread_only=${unreadOnly}`),
  notificationUnreadCount: async (signal?: AbortSignal) => (await request<Page<InAppNotification>>('/notifications?page=1&page_size=1&unread_only=true', { signal })).total,
  readNotification: (id: string) => request<InAppNotification>(`/notifications/${id}/read`, { method: 'POST' }),
  knowledgeConfiguration: () => request<KnowledgeConfiguration>("/knowledge/configuration"),
  knowledgeCategories: () => request<KnowledgeCategory[]>("/knowledge/categories"),
  updateKnowledgeCategory: (id: string, name: string) => request<KnowledgeCategory>(`/knowledge/categories/${id}`, { method: 'PATCH', body: JSON.stringify({ name }) }),
  deleteKnowledgeCategory: (id: string) => request<void>(`/knowledge/categories/${id}`, { method: 'DELETE' }),
  knowledgeChangeRequests: () => request<KnowledgeChangeRequest[]>("/knowledge/change-requests"),
  applyKnowledgeChange: (id: string, action: KnowledgeChangeAction, reason: string, documentId?: string) => request<KnowledgeChangeRequest>(`/knowledge/collections/${id}/change-requests`, { method: "POST", body: JSON.stringify({ action, reason, document_id: documentId || null }) }),
  decideKnowledgeChange: (id: string, action: "APPROVE" | "REJECT", comment: string) => request<KnowledgeChangeRequest>(`/knowledge/change-requests/${id}/decision`, { method: "POST", body: JSON.stringify({ action, comment }) }),
  deleteKnowledgeCollection: (id: string) => request<void>(`/knowledge/collections/${id}`, { method: "DELETE" }),
  createKnowledgeCategory: (name: string, parentId: string | null, scope: 'PERSONAL' | 'SHARED' = 'PERSONAL') => request<KnowledgeCategory>("/knowledge/categories", { method: "POST", body: JSON.stringify({ name, parent_id: parentId, scope }) }),
  knowledgePublications: () => request<KnowledgePublication[]>("/knowledge/publications"),
  applyKnowledgePublication: (collectionId: string, reason: string) => request<KnowledgePublication>(`/knowledge/collections/${collectionId}/publication`, { method: "POST", body: JSON.stringify({ reason }) }),
  withdrawKnowledgePublication: (collectionId: string) => request<KnowledgeCollection>(`/knowledge/collections/${collectionId}/withdraw`, { method: "POST" }),
  decideKnowledgePublication: (id: string, action: "APPROVE" | "REJECT", comment: string) => request<KnowledgePublication>(`/knowledge/publications/${id}/decision`, { method: "POST", body: JSON.stringify({ action, comment }) }),
  updateKnowledgeCollection: (id: string, details: { name: string; description: string; category_id: string }) => request<KnowledgeCollection>(`/knowledge/collections/${id}`, { method: "PATCH", body: JSON.stringify(details) }),
  createKnowledgeCollection: (name: string, details: { category_id?: string; description?: string } = {}) =>
    request<KnowledgeCollection>("/knowledge/collections", {
      method: "POST", body: JSON.stringify({ name, visibility: "PRIVATE", ...details }),
    }),
  uploadKnowledgeDocuments: (collectionId: string, files: File[], settings: IndexSettings) => {
    const body = new FormData()
    body.set("collection_id", collectionId)
    body.set("index_settings", JSON.stringify(settings))
    files.forEach(file => body.append("files", file))
    return request<BatchUploadResponse>("/knowledge/documents/batch", { method: "POST", body })
  },
  knowledgeCollections: () => request<KnowledgeCollection[]>("/knowledge/collections"),
  knowledgeDocuments: (collectionId: string) =>
    request<Page<KnowledgeDocument>>(
      `/knowledge/documents?collection_id=${encodeURIComponent(collectionId)}&page=1&page_size=100`,
    ),
  knowledgeDocument: (documentId: string) =>
    request<KnowledgeDocumentDetail>(`/knowledge/documents/${documentId}`),
  knowledgePageText: (documentId: string, page: number) =>
    request<KnowledgePageText>(`/knowledge/documents/${documentId}/pages/${page}/text`),
  saveKnowledgePageText: (documentId: string, page: number, version: number, text: string) =>
    request<KnowledgeDocument>(`/knowledge/documents/${documentId}/pages/${page}/text-review`, {
      method: "PUT", body: JSON.stringify({ index_version: version, text }),
    }),
  knowledgeSourceFile: (id: string, signal: AbortSignal) =>
    knowledgeBlob(`/knowledge/documents/${encodeURIComponent(id)}/file`, signal, "原始文件读取失败"),
  knowledgeOcrEvidence: (id: string, attempt: number, version: number, signal: AbortSignal) =>
    knowledgeBlob(`/knowledge/documents/${encodeURIComponent(id)}/ocr-evidence/${attempt}?index_version=${version}`, signal, "原图局部读取失败"),
  knowledgeDocumentGuide: (documentId: string) =>
    request<KnowledgeDocumentGuide>(`/knowledge/documents/${documentId}/guide`),
  reindexKnowledgeDocument: (documentId: string, settings?: IndexSettings) =>
    request<KnowledgeDocument>(`/knowledge/documents/${documentId}/reindex?background=true`, {
      method: "POST", body: settings ? JSON.stringify(settings) : undefined,
    }),
  deleteKnowledgeDocument: (documentId: string) =>
    request<KnowledgeDocument>(`/knowledge/documents/${documentId}`, { method: "DELETE" }),
  searchKnowledge: (collectionId: string, query: string, topK: number) =>
    request<KnowledgeSearchResponse>("/knowledge/search", {
      method: "POST",
      body: JSON.stringify({ collection_id: collectionId, query, top_k: topK }),
    }),
  procurements: (params = "page=1&page_size=100") =>
    request<Page<Procurement>>(`/procurements?${params}`),
  procurement: (requestId: string) => request<Procurement>(`/procurements/${requestId}`),
  deleteProcurement: (requestId: string, version: number) => request<{ deleted_ids: string[] }>(`/procurements/${requestId}`, { method: 'DELETE', body: JSON.stringify({ version }) }),
  deleteProcurements: (items: { id: string; version: number }[]) => request<{ deleted_ids: string[] }>('/procurements/batch-delete', { method: 'POST', body: JSON.stringify({ items }) }),
  reopenProcurement: (requestId: string, version: number) => request<Procurement>(`/procurements/${requestId}/reopen`, { method: 'POST', body: JSON.stringify({ version }) }),
  requestProcurementVoid: (requestId: string, version: number, reason: string, key: string) => request<ProcurementSubmission>(`/procurements/${requestId}/void-request`, { method: 'POST', headers: { 'Idempotency-Key': key }, body: JSON.stringify({ version, reason }) }),
  createProcurement: (payload: ProcurementDraftInput) =>
    request<Procurement>("/procurements", { method: "POST", body: JSON.stringify(payload) }),
  updateProcurement: (requestId: string, payload: Partial<ProcurementDraftInput> & { version: number }) =>
    request<Procurement>(`/procurements/${requestId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  buildProcurementPlan: (requestId: string) =>
    request<ProcurementPlan>(`/procurements/${requestId}/plan`, { method: "POST" }),
  approvalPreview: (requestId: string) =>
    request<ApprovalPreview>(`/procurements/${requestId}/approval-preview`),
  submitProcurement: (requestId: string, version: number, idempotencyKey: string, reportId?: string) =>
    request<ProcurementSubmission>(`/procurements/${requestId}/submit`, {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify({ version, report_id: reportId }),
    }),
  cancelProcurement: (requestId: string, version: number, idempotencyKey: string) =>
    request<{ request_id: string; purchase_status: "CANCELLED"; version: number }>(
      `/procurements/${requestId}/cancel`,
      {
        method: "POST",
        headers: { "Idempotency-Key": idempotencyKey },
        body: JSON.stringify({ version }),
      },
    ),
  transitionFulfillment: (
    requestId: string,
    targetStatus: FulfillmentStatus,
    version: number,
    note: string | null,
    idempotencyKey: string,
  ) => request<FulfillmentTransitionResult>(
    `/procurements/${requestId}/fulfillment-transition`,
    {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify({ target_status: targetStatus, version, note }),
    },
  ),
  approvalTasks: (view: "pending" | "processed") =>
    request<Page<ApprovalInboxItem>>(`/approvals/tasks?view=${view}&page=1&page_size=100`),
  approvalTask: (taskId: string) => request<ApprovalTaskDetail>(`/approvals/tasks/${taskId}`),
  decideApproval: (
    taskId: string,
    payload: { action: "APPROVE" | "REJECT"; comment: string | null },
    idempotencyKey: string,
  ) => request<ApprovalDecisionResult>(`/approvals/tasks/${taskId}/decision`, {
    method: "POST",
    headers: { "Idempotency-Key": idempotencyKey },
    body: JSON.stringify(payload),
  }),
  approvalRules: () => request<ApprovalRule[]>("/admin/approval-rules"),
  createApprovalRule: (payload: Omit<ApprovalRule, "id" | "created_at" | "updated_at">) =>
    request<ApprovalRule>("/admin/approval-rules", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  updateApprovalRule: (ruleId: string, payload: Partial<ApprovalRule>) =>
    request<ApprovalRule>(`/admin/approval-rules/${ruleId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  inventoryItems: (params = "page=1&page_size=100") =>
    request<Page<InventoryItem>>(`/inventory/items?${params}`),
  createInventoryItem: (payload: Omit<InventoryItem, "id" | "created_at" | "updated_at">) =>
    request<InventoryItem>("/inventory/items", { method: "POST", body: JSON.stringify(payload) }),
  updateInventoryItem: (itemId: string, payload: Partial<InventoryItem>) =>
    request<InventoryItem>(`/inventory/items/${itemId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  suppliers: (query = '') => request<Page<Supplier>>(`/suppliers?page=1&page_size=100&query=${encodeURIComponent(query)}`),
  supplierExtraction: (documentId: string) => request<SupplierExtraction | null>(`/knowledge/documents/${documentId}/supplier-extraction`),
  requestSupplierExtraction: (documentId: string) => request<SupplierExtraction>(`/knowledge/documents/${documentId}/supplier-extraction`, { method: 'POST' }),
  supplierDossiers: (status = 'PENDING', page = 1) => request<Page<SupplierDossier>>(`/supplier-dossiers?status=${status}&page=${page}&page_size=20`),
  supplierDossier: (id: string) => request<SupplierDossier>(`/supplier-dossiers/${id}`),
  confirmSupplierDossier: (id: string, body: SupplierDossierConfirmation) => request<SupplierDossier>(`/supplier-dossiers/${id}/confirm`, { method: 'POST', body: JSON.stringify(body) }),
  rejectSupplierDossier: (id: string, version: number, reason: string) => request<SupplierDossier>(`/supplier-dossiers/${id}/reject`, { method: 'POST', body: JSON.stringify({version, reason}) }),
  supplierReviewers: (id: string) => request<{ id: string; username: string; granted: boolean }[]>(`/knowledge/collections/${id}/supplier-reviewers`),
  grantSupplierReviewer: (id: string, reviewerId: string) => request(`/knowledge/collections/${id}/supplier-reviewers`, { method: 'POST', body: JSON.stringify({reviewer_id: reviewerId}) }),
  revokeSupplierReviewer: (id: string, reviewerId: string) => request(`/knowledge/collections/${id}/supplier-reviewers/${reviewerId}`, { method: 'DELETE' }),
  createSupplier: (payload: { name: string; active: boolean; demo_data?: boolean }) =>
    request<Supplier>("/suppliers", { method: "POST", body: JSON.stringify(payload) }),
  updateSupplier: (supplierId: string, payload: { name?: string; active?: boolean; background?: SupplierBackground | null; demo_data?: boolean }) =>
    request<Supplier>(`/suppliers/${supplierId}`, {
      method: "PATCH",
      body: JSON.stringify(payload),
    }),
  supplierQuotes: () => request<Page<SupplierQuote>>("/supplier-quotes?page=1&page_size=100"),
  createSupplierQuote: (payload: { supplier_id: string; inventory_item_id: string; unit_price: string; quoted_at: string; source_type?: QuoteSource; source_url?: string; source_reference?: string; specification?: string; terms?: string; confirmed?: boolean; valid_until?: string }) =>
    request<SupplierQuote>("/supplier-quotes", { method: "POST", body: JSON.stringify(payload) }),
  agentRuns: (params = "page=1&page_size=100") =>
    request<Page<AgentRunSummary>>(`/agent-runs?${params}`),
  agentRun: (runId: string) => request<AgentRunDetail>(`/agent-runs/${runId}`),
  agentRunEvents: (runId: string, lastEventId = 0) => requestAgentEvents(runId, lastEventId),
  workflowRun: (runId: string) => request<WorkflowRunDetail>(`/workflows/runs/${runId}`),
  mcpServers: () => request<MCPServer[]>("/mcp/servers"),
  mcpTools: () => request<MCPTool[]>("/mcp/tools"),
  testMcpTool: (toolId: string, args: Record<string, unknown>) =>
    request<MCPToolTestResult>(`/mcp/tools/${toolId}/test`, {
      method: "POST",
      body: JSON.stringify({ arguments: args }),
    }),
}
