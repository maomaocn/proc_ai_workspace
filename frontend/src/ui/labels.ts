const statuses: Record<string, string> = {
  DRAFT: '草稿', SUBMITTED: '已提交', PENDING_APPROVAL: '审批中', APPROVED: '已通过',
  REJECTED: '已驳回', ORDERED: '已下单', RECEIVED: '已收货', CLOSED: '已关闭', CANCELLED: '已取消',
  VOID_PENDING: '作废待审批', VOIDED: '已作废',
  CREATED: '已创建', RUNNING: '运行中', SUCCEEDED: '已完成', FAILED: '失败',
  WAITING: '尚未轮到', PENDING: '待处理', SKIPPED: '已跳过', WAITING_USER: '等待确认',
  WAITING_APPROVAL: '等待审批', COMPLETED: '已完成', CONFIRMED: '已确认',
  READY: '可检索', INDEXING: '索引中', DELETED: '已删除', HEALTHY: '正常', UNHEALTHY: '异常', UNKNOWN: '未知',
}
const roles: Record<string, string> = {
  EMPLOYEE: '普通员工', APPROVER: '审批人', PROCUREMENT: '采购人员', ADMIN: '业务管理员',
  TECH_ADMIN: '技术运维', SUPER_ADMIN: '超级管理员',
}
export function displayStatus(value: string | null | undefined): string { return value ? statuses[value] || value : '—' }
export function displayRole(value: string): string { return roles[value] || value }
