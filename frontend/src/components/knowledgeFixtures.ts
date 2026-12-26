import type { ChatSession, KnowledgeCategory, KnowledgeCollection, KnowledgePublication } from "../api/types"
export const categories: KnowledgeCategory[] = [
  { id: "research", name: "研发材料类", parent_id: null, created_by: null, is_system: true },
  { id: "supplies", name: "耗材", parent_id: "research", created_by: null, is_system: true },
  { id: "office", name: "办公用品类", parent_id: null, created_by: null, is_system: true },
  { id: "custom", name: "研发材料类01", parent_id: null, created_by: "employee-1", is_system: false },
]
export const libraries: KnowledgeCollection[] = [
  { id: "a", name: "我的耗材资料", category_id: "supplies", category_path: ["研发材料类", "耗材"], description: "耗材规格与采购规则", visibility: "PRIVATE", publication_status: "NONE", created_by: "employee-1", creator_name: "employee", effective_permission: "ADMIN", document_count: 1, created_at: "", updated_at: "" },
  { id: "b", name: "公共研发资料", category_id: "research", category_path: ["研发材料类"], visibility: "PUBLIC", publication_status: "APPROVED", created_by: "other", creator_name: "other", effective_permission: "READ", document_count: 2, created_at: "", updated_at: "" },
  { id: "c", name: "公共办公资料", category_id: "office", category_path: ["办公用品类"], visibility: "PUBLIC", publication_status: "APPROVED", created_by: "other", creator_name: "other", effective_permission: "READ", document_count: 1, created_at: "", updated_at: "" },
]
export const conversation: ChatSession = { id: "session-1", owner_id: "employee-1", title: "新的采购对话", archived_at: null, knowledge_category_id: "research", knowledge_collection_ids: [], created_at: "", updated_at: "" }
export const publication: KnowledgePublication = { id: "p1", collection_id: "a", collection_name: "我的耗材资料", applicant_id: "employee-1", applicant_name: "employee", status: "PENDING", reason: "供团队核对采购规格", snapshot: { name: "我的耗材资料", description: "规格资料", category_path: ["研发材料类", "耗材"], documents: [{ id: "d1", filename: "耗材规格.md", sha256: "hash", index_version: 1 }] }, review_comment: null, reviewer_id: null, reviewed_at: null, created_at: "" }
