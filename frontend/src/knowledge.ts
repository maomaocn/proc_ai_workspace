import type { SplitMode } from "./api/types"

export function knowledgeChangeLabel(action: string): string {
  return ({ DELETE_COLLECTION: "删除知识库", DELETE_DOCUMENT: "删除文档", WITHDRAW_PUBLICATION: "撤回公开" } as Record<string, string>)[action] || action
}

export function splitLabel(mode: SplitMode): string {
  return { recursive: "递归切分", fixed: "固定长度", overlap: "重叠窗口", paragraph: "按段落", semantic: "语义切分", legacy: "原有切分" }[mode]
}

export function stageLabel(stage: string): string {
  return ({ QUEUED: "等待处理", PARSING: "解析原文", OCR: "PDF 恢复 Agent 正在识别", SPLITTING: "切分文档", EMBEDDING: "生成向量", WRITING: "写入索引", READY: "可检索", DUPLICATE: "正文重复", FAILED: "处理失败" } as Record<string, string>)[stage] || stage
}

import type { KnowledgeCategory } from "./api/types"

export function categoryTree(rows: KnowledgeCategory[], parent: string | null = null, depth = 0): (KnowledgeCategory & { depth: number })[] {
  if (depth >= 6) return []
  const order = ["研发材料类", "办公用品类", "公司福利类", "通用资料", "耗材", "小型设备", "大型设备"]
  return rows.filter(row => row.parent_id === parent).sort((a,b) => {
    const rank = (row: KnowledgeCategory) => row.is_system && order.includes(row.name) ? order.indexOf(row.name) : 100
    return rank(a) - rank(b) || a.name.localeCompare(b.name, "zh-CN")
  }).flatMap(row => [
    { ...row, depth }, ...categoryTree(rows, row.id, depth + 1),
  ])
}
export function categoryBranch(rows: KnowledgeCategory[], id: string): Set<string> {
  const branch = new Set([id])
  for (let depth = 0; depth < 6; depth++) rows.forEach(row => { if (row.parent_id && branch.has(row.parent_id)) branch.add(row.id) })
  return branch
}
export function publicationLabel(status?: string): string {
  return ({ NONE: "个人私有", PENDING: "公开审核中", APPROVED: "已公开", REJECTED: "公开申请已驳回" } as Record<string, string>)[status || 'NONE'] || "个人私有"
}
