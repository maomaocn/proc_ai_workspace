import { flushPromises, mount } from '@vue/test-utils'
import { reactive } from 'vue'
import { beforeEach, expect, it, vi } from 'vitest'
import { accessApi } from '../api/access'
import { auth } from '../auth/store'
import AccessManagementView from './AccessManagementView.vue'

const route = reactive({ name: 'access-create' })
const capabilities = new Set(['user:create'])
vi.mock('vue-router', () => ({ useRoute: () => route }))
vi.mock('../auth/store', () => ({ auth: { user: { value: { id: 'actor', account_type: 'admin' } }, can: (code: string) => capabilities.has(code), refreshAccess: vi.fn(async () => {}) } }))
vi.mock('../api/access', () => ({ accessApi: { users: vi.fn(), roles: vi.fn(), groups: vi.fn(), permissions: vi.fn(), departments: vi.fn(), write: vi.fn(), user: vi.fn(), grantOptions: vi.fn(), menus: vi.fn(), delegation: vi.fn() } }))
const global = { stubs: { RouterLink: { template: '<a><slot /></a>' } } }
beforeEach(() => {
  auth.user.value!.account_type = 'admin'
  vi.clearAllMocks(); route.name = 'access-create'; capabilities.clear(); capabilities.add('user:create')
  vi.mocked(accessApi.departments).mockResolvedValue([{ id: 'department', name: '研发部' }])
  vi.mocked(accessApi.write).mockResolvedValue({ id: 'created', version: 1 })
})

it('lets a creation-only admin create an employee without reading user lists or copying grants', async () => {
  const wrapper = mount(AccessManagementView, { global }); await flushPromises()
  expect(accessApi.users).not.toHaveBeenCalled()
  expect(wrapper.findAll('option').map(x => x.text())).not.toContain('管理员')
  const inputs = wrapper.findAll('input')
  await inputs[0]!.setValue('new_employee')
  await inputs[1]!.setValue('新员工')
  await inputs[2]!.setValue('PrivatePassword123!')
  await inputs[3]!.setValue('PrivatePassword123!')
  await inputs[4]!.setValue(true)
  await wrapper.get('form').trigger('submit'); await flushPromises()
  expect(accessApi.write).toHaveBeenCalledOnce()
  const [method, path, body, key] = vi.mocked(accessApi.write).mock.calls[0]!
  expect(method).toBe('POST'); expect(path).toBe('/users')
  expect(body).toEqual(expect.objectContaining({ account_type: 'employee', username: 'new_employee', confirmed: true }))
  expect(body).not.toHaveProperty('role_ids'); expect(body).not.toHaveProperty('group_ids')
  expect(key).toMatch(/^[a-f\d-]{36}$/)
  wrapper.unmount()
})

it('keeps the same idempotency key and input after an uncertain creation failure', async () => {
  vi.mocked(accessApi.write).mockRejectedValueOnce(new Error('timeout'))
  const wrapper = mount(AccessManagementView, { global }); await flushPromises()
  await wrapper.get('input').setValue('pending_user')
  await wrapper.get('form').trigger('submit'); await flushPromises()
  expect(wrapper.get('[role=alert]').text()).toContain('刷新确认结果')
  expect((wrapper.get('input').element as HTMLInputElement).value).toBe('pending_user')
  await wrapper.get('form').trigger('submit'); await flushPromises()
  const calls = vi.mocked(accessApi.write).mock.calls
  expect(calls[0]![3]).toBe(calls[1]![3])
  wrapper.unmount()
})

it('shows implemented permission dependencies as a read-only directory', async () => {
  route.name = 'access-permissions'; capabilities.add('permission:list')
  vi.mocked(accessApi.permissions).mockResolvedValue([{ id: 'p', code: 'supplier:manage', name: '核对供应商', module: '供应商', is_system_management: false, dependencies: ['supplier:view'] }])
  const wrapper = mount(AccessManagementView, { global }); await flushPromises()
  expect(wrapper.text()).toContain('supplier:view')
  expect(wrapper.text()).toContain('由系统维护')
  expect(wrapper.findAll('button').some(x => x.text() === '新增')).toBe(false)
  wrapper.unmount()
})


it('explains an empty admin delegation and prevents offering ungrantable roles', async () => {
  route.name = 'access-users'
  for (const code of ['user:list', 'user:assign_role', 'user:assign_permission', 'role:list', 'permission:list']) capabilities.add(code)
  const user = { id: 'employee', username: 'employee', account_type: 'employee' as const, department: { id: 'd', name: '研发部' }, roles: ['EMPLOYEE' as const], is_active: true, created_at: '', version: 1 }
  vi.mocked(accessApi.users).mockResolvedValue({ items: [user], page: 1, page_size: 10, total: 1 })
  vi.mocked(accessApi.roles).mockResolvedValue([{ id: 'r', code: 'PROCUREMENT', name: '采购员', description: '', active: true, is_builtin: true, version: 1, permission_ids: ['p'] }])
  vi.mocked(accessApi.permissions).mockResolvedValue([{ id: 'p', code: 'supplier:view', name: '查看供应商', module: '供应商', is_system_management: false, dependencies: [] }])
  vi.mocked(accessApi.user).mockResolvedValue({ user, roles: [], grants: [], groups: [], sources: [] })
  vi.mocked(accessApi.grantOptions).mockResolvedValue({ role_ids: [], permission_ids: [], can_edit: false, reason: 'admin 尚无可授予范围。请由超级管理员在管理员委派中配置。' })
  const wrapper = mount(AccessManagementView, { global }); await flushPromises()
  await wrapper.get('button.text-button').trigger('click'); await flushPromises()
  const dialog = wrapper.get('[role=dialog]')
  expect(dialog.text()).toContain('尚无可授予范围')
  expect(dialog.text()).not.toContain('采购员')
  expect(dialog.findAll('button').find(button => button.text() === '保存')?.attributes('disabled')).toBeDefined()
  await dialog.get('form').trigger('submit'); await flushPromises()
  expect(accessApi.write).not.toHaveBeenCalled()
  wrapper.unmount()
})


it('assigns permissions directly to a group without requiring any role', async () => {
  route.name = 'access-groups'; auth.user.value!.account_type = 'super_admin'
  capabilities.add('group:list'); capabilities.add('permission:list')
  vi.mocked(accessApi.groups).mockResolvedValue([])
  vi.mocked(accessApi.permissions).mockResolvedValue([{ id: 'inventory', code: 'inventory:view', name: '查看库存', module: '库存', is_system_management: false, dependencies: [] }, { id: 'protected', code: 'delegation:update', name: '维护受保护委派', module: '委派', is_system_management: true, dependencies: [], assignable_to_group: false }])
  const wrapper = mount(AccessManagementView, { global }); await flushPromises()
  await wrapper.findAll('button').find(x => x.text().includes('新增'))!.trigger('click')
  const dialog = wrapper.get('[role=dialog]')
  expect(dialog.text()).not.toContain('维护受保护委派')
  await dialog.get('input[pattern]').setValue('InventoryGroup')
  const name = dialog.findAll('label').find(label => label.text().startsWith('名称'))!
  await name.get('input').setValue('库存资料组')
  const permission = dialog.findAll('label').find(label => label.text().includes('查看库存'))!
  await permission.get('input').setValue(true)
  await dialog.get('form').trigger('submit'); await flushPromises()
  expect(accessApi.write).toHaveBeenCalledWith('POST', '/groups', expect.objectContaining({ role_ids: [], permission_ids: ['inventory'] }), expect.any(String))
  wrapper.unmount()
})

it('allows an ordinary user with menu permissions to configure menus using menu-provided options', async () => {
  route.name = 'access-menus'; auth.user.value!.account_type = 'employee'; capabilities.clear()
  for (const code of ['menu:list', 'menu:create', 'menu:update', 'menu:delete']) capabilities.add(code)
  vi.mocked(accessApi.menus).mockResolvedValue({ items: [], components: {}, permission_options: [] })
  const wrapper = mount(AccessManagementView, { global }); await flushPromises()
  expect(accessApi.permissions).not.toHaveBeenCalled()
  expect(accessApi.users).not.toHaveBeenCalled()
  await wrapper.findAll('button').find(x => x.text().includes('新增'))!.trigger('click')
  const dialog = wrapper.get('[role=dialog]')
  const name = dialog.findAll('label').find(label => label.text().startsWith('名称'))!
  await name.get('input').setValue('获授权用户创建的目录')
  await dialog.get('select[aria-label="菜单类型"]').setValue('DIRECTORY')
  await dialog.get('form').trigger('submit'); await flushPromises()
  expect(accessApi.write).toHaveBeenCalledWith('POST', '/menus', expect.objectContaining({ kind: 'DIRECTORY', name: '获授权用户创建的目录' }), expect.any(String))
  wrapper.unmount()
})

it('keeps menu list access separate from menu editing', async () => {
  route.name = 'access-menus'; auth.user.value!.account_type = 'employee'; capabilities.clear(); capabilities.add('menu:list')
  vi.mocked(accessApi.menus).mockResolvedValue({ items: [{ id: 'm', name: '只读目录', kind: 'DIRECTORY', icon: 'menu', sort: 0, version: 1, active: true, permission_ids: [] }], components: {}, permission_options: [] })
  const wrapper = mount(AccessManagementView, { global }); await flushPromises()
  expect(wrapper.findAll('button').some(button => button.text().includes('新增'))).toBe(false)
  await wrapper.findAll('button').find(button => button.text() === '查看')!.trigger('click')
  const dialog = wrapper.get('[role=dialog]')
  expect(dialog.findAll('button').some(button => button.text() === '保存')).toBe(false)
  expect(accessApi.write).not.toHaveBeenCalled()
  wrapper.unmount()
})

it('edits only personal extras while displaying inherited roles as group-managed sources', async () => {
  route.name = 'access-users'
  for (const code of ['user:list', 'user:assign_role', 'user:assign_permission', 'permission:list']) capabilities.add(code)
  const user = { id: 'manager', username: 'manager', account_type: 'employee' as const, department: { id: 'd', name: '研发部' }, roles: ['APPROVER' as const], is_active: true, created_at: '', version: 1 }
  vi.mocked(accessApi.users).mockResolvedValue({ items: [user], page: 1, page_size: 10, total: 1 })
  vi.mocked(accessApi.permissions).mockResolvedValue([{ id: 'menu', code: 'menu:list', name: '查看菜单', module: '菜单', is_system_management: false, dependencies: [] }])
  vi.mocked(accessApi.user).mockResolvedValue({ user, roles: [{ id: 'link', role_id: 'approver', code: 'APPROVER', name: '审批员', source: 'GROUP', group_id: 'g', group_name: '审批组', grantor_id: null, editable: false }], groups: [{ id: 'g', name: '审批组', active: true }], grants: [], sources: [] })
  vi.mocked(accessApi.grantOptions).mockResolvedValue({ role_ids: [], permission_ids: ['menu'], can_edit: true, reason: '' })
  const wrapper = mount(AccessManagementView, { global }); await flushPromises()
  await wrapper.get('button.text-button').trigger('click'); await flushPromises()
  const dialog = wrapper.get('[role=dialog]')
  expect(dialog.text()).toContain('来自组：审批组')
  expect(dialog.text()).toContain('个人额外权限')
  expect(dialog.findAll('input[value="approver"]')).toHaveLength(0)
  await dialog.get('input[value="menu"]').setValue(true)
  await dialog.get('form').trigger('submit'); await flushPromises()
  expect(accessApi.write).toHaveBeenCalledWith('PUT', '/users/manager/grants', expect.objectContaining({ permission_ids: ['menu'] }), expect.any(String))
  expect(vi.mocked(accessApi.write).mock.calls[0]![2]).not.toHaveProperty('role_ids')
  wrapper.unmount()
})

it('shows exact delegation omissions and requires an explicit scope completion before saving', async () => {
  route.name = 'access-delegation'; auth.user.value!.account_type = 'super_admin'
  for (const code of ['user:list', 'role:list', 'permission:list']) capabilities.add(code)
  const user = { id: 'admin', username: 'admin', account_type: 'admin' as const, department: { id: 'd', name: '研发部' }, roles: [], is_active: true, created_at: '', version: 1 }
  vi.mocked(accessApi.users).mockResolvedValue({ items: [user], page: 1, page_size: 10, total: 1 })
  vi.mocked(accessApi.roles).mockResolvedValue([{ id: 'reviewer', code: 'APPROVER', name: '采购审批人', description: '', active: true, is_builtin: true, version: 1, permission_ids: ['approval', 'inventory'] }])
  vi.mocked(accessApi.permissions).mockResolvedValue([
    { id: 'approval', code: 'approval:use', name: '处理本人的审批', module: '审批', is_system_management: false, dependencies: [] },
    { id: 'inventory', code: 'inventory:view', name: '查看库存', module: '库存', is_system_management: false, dependencies: [] },
  ])
  vi.mocked(accessApi.delegation).mockResolvedValue({ role_ids: ['reviewer'], permission_ids: ['approval'], group_ids: [], version: 1, allow_create_admin: false })
  const wrapper = mount(AccessManagementView, { global }); await flushPromises()
  await wrapper.get('button.text-button').trigger('click'); await flushPromises()
  const dialog = wrapper.get('[role=dialog]')
  expect(dialog.get('[aria-label="转授权缺项"]').text()).toContain('查看库存（inventory:view）')
  expect((dialog.get('input[value="inventory"]').element as HTMLInputElement).checked).toBe(false)
  await dialog.get('input[required][type="checkbox"]').setValue(true)
  expect(dialog.findAll('button').find(b => b.text() === '保存')!.attributes('disabled')).toBeDefined()
  await dialog.get('form').trigger('submit'); await flushPromises()
  expect(accessApi.write).not.toHaveBeenCalled()
  await dialog.findAll('button').find(b => b.text() === '补齐所选角色权限')!.trigger('click')
  expect((dialog.get('input[value="inventory"]').element as HTMLInputElement).checked).toBe(true)
  expect(dialog.find('[aria-label="转授权缺项"]').exists()).toBe(false)
  await dialog.get('form').trigger('submit'); await flushPromises()
  expect(accessApi.write).toHaveBeenCalledWith('PUT', '/delegations/admin', expect.objectContaining({ role_ids: ['reviewer'], permission_ids: ['approval', 'inventory'] }), expect.any(String))
  wrapper.unmount()
})

it('allows cancelling an unnecessary role instead of expanding the scope and blocks management roles', async () => {
  route.name = 'access-delegation'; auth.user.value!.account_type = 'super_admin'
  for (const code of ['user:list', 'role:list', 'permission:list']) capabilities.add(code)
  const user = { id: 'admin', username: 'admin', account_type: 'admin' as const, department: { id: 'd', name: '研发部' }, roles: [], is_active: true, created_at: '', version: 1 }
  vi.mocked(accessApi.users).mockResolvedValue({ items: [user], page: 1, page_size: 10, total: 1 })
  vi.mocked(accessApi.roles).mockResolvedValue([
    { id: 'reviewer', code: 'APPROVER', name: '采购审批人', description: '', active: true, is_builtin: true, version: 1, permission_ids: ['approval'] },
    { id: 'ops', code: 'TECH_ADMIN', name: '技术运维', description: '', active: true, is_builtin: true, version: 1, permission_ids: ['system'] },
  ])
  vi.mocked(accessApi.permissions).mockResolvedValue([
    { id: 'approval', code: 'approval:use', name: '审批', module: '审批', is_system_management: false, dependencies: [] },
    { id: 'system', code: 'ops:view', name: '查看运行监控', module: '运维', is_system_management: true, dependencies: [] },
  ])
  vi.mocked(accessApi.delegation).mockResolvedValue({ role_ids: ['reviewer'], permission_ids: [], group_ids: [], version: 1, allow_create_admin: false })
  const wrapper = mount(AccessManagementView, { global }); await flushPromises()
  await wrapper.get('button.text-button').trigger('click'); await flushPromises()
  const dialog = wrapper.get('[role=dialog]')
  expect(dialog.get('input[value="ops"]').attributes('disabled')).toBeDefined()
  expect(dialog.findAll('h3').some(h => h.text() === '运维')).toBe(false)
  await dialog.get('input[value="reviewer"]').setValue(false)
  expect(dialog.find('[aria-label="转授权缺项"]').exists()).toBe(false)
  await dialog.get('form').trigger('submit'); await flushPromises()
  expect(accessApi.write).toHaveBeenCalledWith('PUT', '/delegations/admin', expect.objectContaining({ role_ids: [], permission_ids: [] }), expect.any(String))
  wrapper.unmount()
})
