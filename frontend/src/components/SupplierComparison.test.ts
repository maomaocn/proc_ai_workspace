import { mount, RouterLinkStub } from "@vue/test-utils"
import { expect, it } from "vitest"
import { sampleReport } from "../analysisFixtures"
import type { SupplierReview } from "../api/types"
import SupplierComparison from "./SupplierComparison.vue"

function fixture() {
  const report = structuredClone(sampleReport)
  report.facts.supplier_review = {
    version: "v1", rules: "价格30、供货25、交期20、保修15、凭证10；未知项计0。", document_count: 12,
    chunk_count: 46, supplier_count: 4, shortlisted_count: 3, target_count: 3,
    shortlist_ids: ["1", "2", "3"], weights: {}, warnings: [], scan_status: "SCANNED",
    note: "三家入围用于比较；候补不等于符合采购执行条件。",
    ranking: ["1", "2", "3", "4"].map((id, index) => ({
      id, name: `公司${id}`, rank: index + 1, shortlisted: index < 3, total_score: "80.00",
      comparison_status: index < 2 ? "符合记载条件" : "待补齐条件", executable: index < 2,
      coverage: 85, selection_reason: index < 3 ? "依据统一评分入围" : "未进入前三",
      reasons: ["记载库存20台", "价格单价3000元", "交期7天", "售后保修未提供"], evidence_ids: ["knowledge:1"],
      criteria: ["价格", "供货", "交期", "保修", "凭证"].map((label, i) => ({key: label, label, weight: 20, score: i === 3 ? null : "20.00", basis: "原文记载", evidence_ids: ["knowledge:1"]})),
    })),
  } satisfies SupplierReview
  report.facts.sources["knowledge:1"] = { kind: "KNOWLEDGE_SUPPLIER", document_id: "doc-1", chunk_id: "chunk-1", filename: "原供应商档案.md", page_number: 5 }
  return report
}

it("compares three companies, omits companies outside the lists and links the exact original chunk", () => {
  const wrapper = mount(SupplierComparison, { props: { report: fixture() }, global: { stubs: { RouterLink: RouterLinkStub } } })
  expect(wrapper.findAll("tbody tr")).toHaveLength(3)
  expect(wrapper.text()).toContain("12 份文档、46 个片段")
  expect(wrapper.text()).not.toContain("公司4")
  expect(wrapper.text()).toContain("待核实（计0）")
  expect(wrapper.text()).toContain("待补齐条件")
  expect(wrapper.text()).toContain("原供应商档案.md · 第5页")
  expect(wrapper.findComponent(RouterLinkStub).props("to")).toEqual({ name: "knowledge-document", params: { documentId: "doc-1" }, query: { chunk: "chunk-1" } })
})

it("does not fabricate extra company rows if the selected knowledge scope has fewer than three", () => {
  const report = fixture()
  report.facts.supplier_review!.ranking = report.facts.supplier_review!.ranking.slice(0, 1)
  report.facts.supplier_review!.shortlisted_count = 1
  report.facts.supplier_review!.note = "仅识别到1家，无法补造三家公司。"
  const wrapper = mount(SupplierComparison, { props: { report }, global: { stubs: { RouterLink: RouterLinkStub } } })
  expect(wrapper.findAll("tbody tr")).toHaveLength(1)
  expect(wrapper.text()).toContain("无法补造三家公司")
})

it("lists at most three formal suppliers and three distinct alternates with their dossier links", () => {
  const report = fixture()
  const review = report.facts.supplier_review!
  const example = review.ranking[0]!
  review.alternate_ids = ["4", "5", "6", "7"]
  review.supplier_count = 9
  review.ranking = Array.from({ length: 9 }, (_, i) => ({
    ...example, id: String(i + 1), rank: i + 1, name: "供应商-" + (i + 1), shortlisted: i < 3,
  }))
  const wrapper = mount(SupplierComparison, { props: { report }, global: { stubs: { RouterLink: RouterLinkStub } } })
  expect(wrapper.get('.supplier-comparison').text()).toContain('正式入围 3 家，备选 3 家')
  expect(wrapper.findAll("tbody tr")).toHaveLength(6)
  expect(wrapper.findAll(".report-agent-section")).toHaveLength(6)
  expect(wrapper.text()).not.toContain("供应商-7")
  expect(wrapper.text()).not.toContain("供应商-9")
  expect(wrapper.findAllComponents(RouterLinkStub).map(link => link.props("to"))).toContainEqual({
    name: "knowledge-document", params: { documentId: "doc-1" },
    query: { supplier: "供应商-6", supplierChunk: "chunk-1" },
  })
})

it("links each verified supplier field to its original snippet and labels differing quotes", () => {
  const report = fixture()
  const company = report.facts.supplier_review!.ranking[0]!
  company.document_facts = {
    delivery: { value: '18', source_id: 'knowledge:1', excerpt: '交货期：18个工作日' },
  }
  company.facts = {
    delivery: { value: '4', source_id: 'quote:1' },
  }
  const wrapper = mount(SupplierComparison, { props: { report }, global: { stubs: { RouterLink: RouterLinkStub } } })
  const fields = wrapper.get('dl[aria-label="逐项核对知识库原文"]')
  expect(fields.text()).toContain('原文 18 个工作日')
  expect(fields.text()).toContain('交货期：18个工作日')
  expect(fields.text()).toContain('登记报价 4 个工作日')
  expect(fields.text()).toContain('原文 待核对')
  expect(wrapper.findAllComponents(RouterLinkStub)[0]!.props('to')).toMatchObject({ query: { chunk: 'chunk-1' } })
})
