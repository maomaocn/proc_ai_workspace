import { apiRequest } from './client'
import type { User, Department, Page } from './types'

export interface Permission { id: string; code: string; name: string; module: string; is_system_management: boolean; dependencies: string[]; assignable_to_group?: boolean; assignable_to_role?: boolean }
export interface AccessRole { id: string; code: string; name: string; description: string; active: boolean; is_builtin: boolean; version: number; permission_ids: string[] }
export interface Group { legacy_role_code?: string | null; legacy_source?: string | null; id: string; code: string; name: string; description: string; active: boolean; version: number; role_ids: string[]; permission_ids?: string[]; members: { id: string; username: string; version: number; added_by: string; editable: boolean }[] }
export interface AccessMenu { id: string; parent_id?: string | null; name: string; kind: 'PAGE' | 'DIRECTORY' | 'EXTERNAL'; path?: string | null; component_key?: string | null; external_url?: string | null; icon: string; sort: number; active?: boolean; hidden?: boolean; version?: number; permission_ids?: string[]; permissions?: string[] }
export interface AccessSource { code: string; name: string; effective: boolean; reason: string; sources: { kind: string; role?: string; group?: string; grantor_id?: string; enabled: boolean }[] }
export interface MyAccess { route_permissions: Record<string, string[]>; user: User; permissions: string[]; menus: AccessMenu[]; sources: AccessSource[] }
export interface UserDetail { user: User; sources: AccessSource[]; roles: { group_id?: string; group_name?: string; id: string; role_id: string; code: string; name: string; source: string; grantor_id: string | null; editable: boolean }[]; grants: { id: string; permission_id: string; grantor_id: string; editable: boolean }[]; groups: { id: string; name: string; active: boolean }[] }
export interface GrantOptions { role_ids: string[]; permission_ids: string[]; can_edit: boolean; reason: string }
export interface Delegation { role_ids: string[]; permission_ids: string[]; group_ids: string[]; version: number; allow_create_admin: boolean }
const read = <T>(path: string) => apiRequest<T>(`/access${path}`)
export const accessApi = {
  me: () => read<MyAccess>('/me'),
  permissions: () => read<Permission[]>('/permissions'),
  roles: () => read<AccessRole[]>('/roles'),
  groups: () => read<Group[]>('/groups'),
  departments: () => read<Department[]>('/departments'),
  users: (page = 1, q = '', active = '', accountType = '') => read<Page<User>>(`/users?page=${page}&page_size=10&q=${encodeURIComponent(q)}${active ? `&active=${active}` : ''}${accountType ? `&account_type=${accountType}` : ''}`),
  grantOptions: (id: string) => read<GrantOptions>(`/users/${id}/grant-options`),
  user: (id: string) => read<UserDetail>(`/users/${id}`),
  delegation: (id: string) => read<Delegation>(`/delegations/${id}`),
  menus: () => read<{ items: AccessMenu[]; components: Record<string, { name: string; path: string; permissions: string[] }>; permission_options?: Permission[] }>('/menus'),
  write: <T = { id: string; version: number }>(method: string, path: string, body: unknown, key: string) => apiRequest<T>(`/access${path}`, { method, headers: { 'Idempotency-Key': key }, body: JSON.stringify(body) }),
}
