import { flushPromises, mount, RouterLinkStub } from "@vue/test-utils"
import { afterEach, expect, it, vi } from "vitest"
import { api } from "../api/client"
import { sampleReport } from "../analysisFixtures"
import ProcurementReport from "./ProcurementReport.vue"

vi.mock("../api/client", () => ({ api: { analysisReport: vi.fn(), approvalReport: vi.fn() } }))
afterEach(() => { vi.restoreAllMocks(); vi.clearAllMocks(); vi.useRealTimers() })

it("shows the report snapshot in a Chinese procurement requirement table", () => {
  const report = structuredClone(sampleReport)
  report.facts.requirement = {
    priority: "NORMAL", title: "打印机采购", quantity: 10, category: "打印机",
    item_description: "双面打印", unit_price_limit: "5000.00", total_budget: "50000.00",
    max_delivery_workdays: 5, purpose: "采购申请",
  }
  const wrapper = mount(ProcurementReport, { props: { report, submitted: true } })
  const table = wrapper.get(".requirement-table")
  expect(table.get("caption").text()).toBe("采购需求")
  expect(table.findAll("th[scope='row']").map(cell => cell.text())).toEqual([
    "申请标题", "采购品类", "商品描述", "采购数量", "单价上限", "总预算",
    "最晚交货（工作日）", "采购用途", "优先级",
  ])
  expect(table.findAll("td").map(cell => cell.text())).toEqual([
    "打印机采购", "打印机", "双面打印", "10", "¥5,000.00", "¥50,000.00", "5", "采购申请", "普通",
  ])
  wrapper.unmount()
})

it("downloads the frozen report through its assigned approval task", async () => {
  vi.useFakeTimers()
  vi.mocked(api.approvalReport).mockResolvedValue("# Submitted snapshot")
  const createObjectURL = vi.fn(() => "blob:approval-report")
  const revokeObjectURL = vi.fn()
  vi.stubGlobal("URL", class extends URL {
    static createObjectURL = createObjectURL
    static revokeObjectURL = revokeObjectURL
  })
  const click = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {})
  const wrapper = mount(ProcurementReport, { props: { report: sampleReport, submitted: true, approvalTaskId: "task-1" } })
  try {
    await wrapper.get("button").trigger("click")
    await flushPromises()
    expect(api.approvalReport).toHaveBeenCalledExactlyOnceWith("task-1")
    expect(api.analysisReport).not.toHaveBeenCalled()
    expect(createObjectURL).toHaveBeenCalledOnce()
    expect(click).toHaveBeenCalledOnce()
    await vi.advanceTimersByTimeAsync(1000)
    expect(revokeObjectURL).toHaveBeenCalledWith("blob:approval-report")
  } finally { wrapper.unmount(); vi.unstubAllGlobals() }
})

it("keeps ordinary analysis downloads on the existing permission-checked route", async () => {
  vi.mocked(api.analysisReport).mockRejectedValue(new Error("Forbidden"))
  const wrapper = mount(ProcurementReport, { props: { report: sampleReport } })
  await wrapper.get("button").trigger("click")
  await flushPromises()
  expect(api.analysisReport).toHaveBeenCalledExactlyOnceWith(sampleReport.request_id, sampleReport.analysis_id)
  expect(api.approvalReport).not.toHaveBeenCalled()
  expect(wrapper.get('[role="alert"]').text()).toContain("报告下载失败")
  wrapper.unmount()
})

it("shows knowledge-base quote calculations before the shortlist without a registered price", () => {
  const report = structuredClone(sampleReport)
  report.facts.candidates = []
  report.facts.knowledge_quotes = [{
    supplier: "DEMO015", shortlisted: true, quantity: "10", stock: "35",
    unit_price: "4190.00", total_price: "41900.00", budget_difference: "8100.00",
    delivery_workdays: "5", source: "knowledge:15", evidence_ids: ["knowledge:15"],
  }]
  report.facts.supplier_review = {
    version: "v1", rules: "统一评分", document_count: 1, chunk_count: 1, supplier_count: 1,
    shortlisted_count: 1, target_count: 3, shortlist_ids: ["15"], weights: {}, warnings: [],
    scan_status: "SCANNED", note: "",
    ranking: [{
      id: "15", name: "DEMO015", rank: 1, shortlisted: true, total_score: "80.00",
      comparison_status: "符合记载条件", executable: false, coverage: 80,
      selection_reason: "依据知识库原文入围", reasons: [], evidence_ids: [], criteria: [],
    }],
  }
  const wrapper = mount(ProcurementReport, { props: { report } })
  const table = wrapper.get('[aria-label="知识库报价比较"]')
  expect(table.text()).toContain("DEMO015")
  expect(table.text()).toContain("41,900.00")
  expect(table.text()).toContain("8,100.00")
  const shortlist = wrapper.get(".supplier-comparison h4")
  expect(shortlist.text()).toBe("正式入围比较")
  expect(table.element.compareDocumentPosition(shortlist.element) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  wrapper.unmount()
})

it("keeps foreign currency and conditional prices separate, with safe original source links", () => {
  const report = structuredClone(sampleReport)
  report.facts.research_mode = "ONLINE"
  report.facts.market_prices = [{ id: "market:1", product_name: "真实商品", sku: "PART-1", unit_price: "200.00",
    currency: "USD", price_kind: "CONDITIONAL", source_url: "https://vendor.example/product/1", observed_at: "2026-11-21T00:00:00Z",
    specification: "8GB", seller: "官网", verification: "STRUCTURED_PAGE", comparison_status: "NEEDS_SPECIFICATION_AND_TERMS_REVIEW",
    page_title: "真实商品页", conditions: { eligibleCustomerType: "会员" } }]
  report.facts.sources["web:1"] = { kind: "WEB_SEARCH_SNIPPET", reference: "仅搜索摘要", url: "javascript:alert(1)" }
  const wrapper = mount(ProcurementReport, { props: { report } })
  expect(wrapper.text()).toContain("USD 200.00")
  expect(wrapper.text()).toContain("附条件价")
  expect(wrapper.text()).toContain("不与人民币预算直接比较")
  expect(wrapper.get('a[href="https://vendor.example/product/1"]').attributes("rel")).toBe("noopener noreferrer")
  expect(wrapper.find('a[href^="javascript:"]').exists()).toBe(false)
  expect(wrapper.text()).toContain("仅搜索摘要，未核实正文")
  wrapper.unmount()
})

it("reports missing verifiable web prices without substituting demo values", () => {
  const report = structuredClone(sampleReport)
  report.facts.research_mode = "ONLINE"
  report.facts.candidates = []
  report.facts.market_prices = []
  report.facts.blockers = ["缺少真实报价"]
  const wrapper = mount(ProcurementReport, { props: { report } })
  expect(wrapper.get('[role="status"]').text()).toContain("尚未获得可核实")
  expect(wrapper.text()).not.toContain("历史 / 测试 DEMO 报价")
  const mode = wrapper.get('[aria-label="报告模式与提交条件"]')
  expect(mode.text()).toContain("真实报价模式（ONLINE）")
  expect(mode.text()).toContain("已登记候选 0 个")
  expect(mode.text()).toContain("暂不可提交审批")
  expect(mode.text()).toContain("上传文档不会自动创建库存和供应商报价")
  wrapper.unmount()
})

it("renders all five agents, backend-calculated prices, evidence and pending checks in the submitted report", () => {
  const wrapper = mount(ProcurementReport, { props: { report: sampleReport, submitted: true } })
  const table = wrapper.get('[aria-label="分析结论表"]')
  expect(table.findAll("thead th").map(cell => cell.text())).toEqual([
    "分析阶段", "分析结论", "风险等级", "依据与引用",
  ])
  expect(table.findAll('th[scope="row"]').map(cell => cell.text())).toEqual([
    "需求分析", "供应商背景调查", "价格分析", "风险评估", "报告生成",
  ])
  expect(table.get("tbody tr td:nth-child(3)").text()).toBe("中")
  expect(table.text()).toContain("待核对 · 资料待核验")
  expect(wrapper.text()).toContain("随申请提交的报告版本")
  expect(wrapper.text()).toContain("供应商背景待核验")
  expect(wrapper.text()).toContain("后端计算")
  expect(wrapper.text()).toContain("DEMO")
  expect(wrapper.get('[aria-label="报告模式与提交条件"]').text()).toContain("仅用于模拟流程")
  expect(wrapper.text()).toContain("已确认需求")
  wrapper.unmount()
})

it("links the risk rating, each supplier risk and all three quoted suppliers to their evidence", () => {
  const report = structuredClone(sampleReport)
  const example = report.facts.candidates[0]!
  report.facts.candidates = [1, 2, 3].map(i => ({
    ...example, id: `candidate-${i}`, supplier_id: `supplier-${i}`, supplier: `供应商${i}`, source: `quote:${i}`,
  }))
  report.facts.sources["analysis:quote-check"] = {
    kind: "PROCUREMENT_CHECK", reference: "本次报价校验记录", excerpt: "3 条报价符合提交条件。",
  }
  report.risk_review = {
    level: "MEDIUM",
    basis: { detail: "三家供应商背景待核验。", evidence_ids: ["analysis:quote-check"] },
    items: [1, 2, 3].map(i => {
      const source = `supplier:${i}`
      report.facts.sources[source] = {
        kind: "LOCAL_SUPPLIER_DOSSIER", reference: "供应商背景核验台账",
        supplier_name: `供应商${i}`, excerpt: "缺少工商登记。",
      }
      return { title: `供应商${i} · 背景待核验`, detail: "尚无人工核验记录。",
        level: "MEDIUM", evidence_ids: [source, `quote:${i}`] }
    }),
  }
  const certificateSource = "supplier:2:qualifications"
  report.facts.sources[certificateSource] = {
    kind: "SUPPLIER_BACKGROUND_FIXTURE", reference: "supplier_background_demo.json / DEMO004-CERT",
    supplier_name: "供应商2", verification: "SIMULATED", excerpt: "演练数据。有效期至 2026-11-30。已过期。",
  }
  report.risk_review.items[1]!.evidence_ids.push(certificateSource)
  const knowledgeSource = "knowledge:original"
  report.facts.sources[knowledgeSource] = {
    kind: "KNOWLEDGE_CITATION", filename: "检测报告.pdf", document_id: "doc-1", chunk_id: "chunk-2",
    page_number: 3, excerpt_start: 0, excerpt_end: 18, page_review_id: "review-1",
  }
  report.risk_review.items[0]!.evidence_ids.push(knowledgeSource)
  report.agents.report_agent.evidence_ids = ["request:1", "quote:1", "quote:2", "quote:3"]
  const wrapper = mount(ProcurementReport, { props: { report }, global: { stubs: { RouterLink: RouterLinkStub } } })
  const risk = wrapper.get("#report-risk-basis")
  expect(risk.findAll("thead th").map(cell => cell.text())).toEqual([
    "风险事项", "风险等级", "判定依据", "原文引用",
  ])
  const riskRows = risk.findAll("tbody tr")
  expect(riskRows).toHaveLength(4)
  expect(riskRows[0]!.findAll("td").slice(0, 2).map(cell => cell.text())).toEqual([
    "中", "三家供应商背景待核验。",
  ])
  expect(risk.text()).toContain("本次报价校验记录")
  expect(riskRows[1]!.text()).toContain("供应商1 · 供应商背景核验台账")
  expect(riskRows[2]!.text()).toContain("supplier_background_demo.json / DEMO004-CERT")
  expect(riskRows[2]!.text()).toContain("演练数据。有效期至 2026-11-30。已过期。")
  expect(riskRows[1]!.getComponent(RouterLinkStub).props("to")).toEqual({
    name: "knowledge-document", params: { documentId: "doc-1" },
    query: { chunk: "chunk-2", page: "3", excerptStart: "0", excerptEnd: "18" },
  })
  expect(wrapper.get('[aria-label="分析结论表"]').findAll("tbody tr")[4]!.findAll('a[href^="#report-quote-"]').map(a => a.attributes("href"))).toEqual([
    "#report-quote-candidate-1", "#report-quote-candidate-2", "#report-quote-candidate-3",
  ])
  expect(wrapper.text()).not.toContain("提交前待核对事项")
  wrapper.unmount()
})
