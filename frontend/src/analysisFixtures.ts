// Shared deterministic fixtures for report and approval-flow regression tests.
import { analysisAgents, type ProcurementAnalysis, type ProcurementReport, type PurchaseCandidate } from "./api/types"

export const sampleReport: ProcurementReport = {
  analysis_id: "analysis-1", request_id: "request-1", report_version: 1, source_version: 1,
  provider: "MOCK", model: "mock-specialist", generated_at: "2026-11-21T00:00:00Z", summary: "需核对资质后提交审批。",
  sha256: "hash", risk_level: "MEDIUM", recommended_candidate_id: "candidate-1",
  facts: { requirement: { purpose: "研发办公" }, suppliers: [], blockers: [], warnings: ["供应商背景待核验"],
    candidates: [{ id: "candidate-1", supplier_id: "supplier-1", supplier: "演示供应商", model: "研发笔记本", sku: "LAP-1", quantity: 10,
      unit_price: "5000.00", total_price: "50000.00", budget_difference: "10000.00", reference_difference: "-1000.00", stock: 20,
      eligible: true, source: "quote:1", quoted_at: "2026-11-21T00:00:00Z", source_type: "DEMO" }],
    sources: { "request:1": { kind: "CONFIRMED_REQUIREMENT", reference: "已确认需求" } } },
  agents: Object.fromEntries(analysisAgents.map(name => [name, { summary: `${name}已分析`, findings: ["已读取本地证据"], concerns: ["资料待核验"],
    evidence_ids: ["request:1"], risk_level: "MEDIUM", recommended_candidate_id: null }])) as ProcurementReport["agents"],
}

export const readyAnalysis: ProcurementAnalysis = {
  id: sampleReport.analysis_id, request_id: "request-1", run_id: "run-analysis", source_version: 1, report_version: 1,
  status: "READY", current_agent: "COMPLETED", outputs: sampleReport.agents, report: sampleReport, error_code: null,
  created_at: "2026-11-21T00:00:00Z", updated_at: "2026-11-21T00:01:00Z", finished_at: "2026-11-21T00:01:00Z",
}

export const sampleCandidate = {
  id: "candidate-1", request_id: "request-1", item_id: "item-1", supplier_id: "supplier-1", source_quote_id: "quote-1",
  quantity: 10, unit_price: "5000.00", total_price: "50000.00", stock_sufficient: true, within_unit_limit: true, within_total_budget: true,
  item: { id: "item-1", sku: "LAP-1", category: "笔记本电脑", model: "研发笔记本", available_qty: 20, reference_price: "6000.00", active: true },
  supplier: { id: "supplier-1", name: "演示供应商", active: true, demo_data: true },
  source_quote: { id: "quote-1", supplier_id: "supplier-1", inventory_item_id: "item-1", unit_price: "5000.00", currency: "CNY", quoted_at: "2026-11-21T00:00:00Z", source_type: "DEMO", created_at: "",
    supplier: { id: "supplier-1", name: "演示供应商", active: true, demo_data: true },
    inventory_item: { id: "item-1", sku: "LAP-1", category: "笔记本电脑", model: "研发笔记本", available_qty: 20, reference_price: "6000.00", active: true } },
} satisfies PurchaseCandidate
