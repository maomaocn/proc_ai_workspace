import type { Procurement } from '../api/types'

export const deletablePurchaseStatuses = new Set(['DRAFT', 'CLOSED', 'CANCELLED', 'REJECTED', 'VOIDED'])
export function canDeletePurchase(item: Procurement, ownerId?: string) {
  return item.requester_id === ownerId && deletablePurchaseStatuses.has(item.status)
}
export function canEditPurchase(item: Procurement, ownerId?: string) {
  return item.requester_id === ownerId && ['DRAFT', 'REJECTED', 'CANCELLED'].includes(item.status)
}
export type ProcurementAction = 'delete' | 'withdraw' | 'reopen' | 'void'
export interface ProcurementActionRequest { action: ProcurementAction; items: Procurement[] }
