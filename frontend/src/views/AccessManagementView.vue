<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { KeyRound, Plus, Search, Settings2, ShieldCheck, Users } from '@lucide/vue'
import { accessApi, type AccessMenu, type AccessRole, type Delegation, type Group, type GrantOptions, type Permission, type UserDetail } from '../api/access'
import { ApiError } from '../api/client'
import type { Department, User } from '../api/types'
import { auth } from '../auth/store'
import AccessSources from '../components/AccessSources.vue'

const route = useRoute()
const section = computed(() => String(route.name || '').replace('access-', ''))
const titles: Record<string, string> = { users: '用户管理', create: '新建用户', roles: '角色管理', permissions: '权限目录', groups: '用户组', menus: '菜单管理', delegation: '管理员委派' }
const descriptions: Record<string, string> = { users: '管理账号状态和个人额外权限；组及角色继承在用户组中维护。', create: '账号创建后加入用户组，按需补充个人额外权限。', roles: '按实际功能组合权限，修改后影响引用该角色的组及其成员。', permissions: '权限目录与实际后端接口绑定，由系统维护。', groups: '为组直接配置页面和操作权限，再添加成员；用户额外权限单独保留。', menus: '维护已有页面的入口、排序和显示状态。页面及接口继续独立鉴权。', delegation: '管理员本人可用的权限，与允许其向员工授予的范围分别设置。' }
const loading = ref(true), busy = ref(false), error = ref(''), notice = ref('')
const users = ref<User[]>([]), roles = ref<AccessRole[]>([]), permissions = ref<Permission[]>([]), groups = ref<Group[]>([]), menus = ref<AccessMenu[]>([]), departments = ref<Department[]>([])
const components = ref<Record<string, { name: string; path: string; permissions: string[] }>>({})
const page = ref(1), total = ref(0), search = ref(''), active = ref('')
const superuser = computed(() => auth.user.value?.account_type === 'super_admin')
const can = (code: string) => auth.can(code)
const permissionGroups = computed(() => [...new Set(permissions.value.map(p => p.module))].map(module => ({ module, rows: permissions.value.filter(p => p.module === module) })))
const grantOptions = ref<GrantOptions | null>(null)
const usableRoles = computed(() => roles.value.filter(r => r.active && !['SUPER_ADMIN', 'ADMIN', 'admin_base'].includes(r.code)))
const canEditMenu = computed(() => can(selected.value ? 'menu:update' : 'menu:create'))
const canEditGrants = computed(() => modal.value !== 'grants' || Boolean(grantOptions.value?.can_edit))
const displayedPermissionGroups = computed(() => permissionGroups.value.map(group => ({ ...group, rows: group.rows.filter(p => (modal.value !== 'delegation' || (!p.is_system_management && p.code !== 'user:create_admin')) && (modal.value !== 'grants' || Boolean(grantOptions.value?.permission_ids.includes(p.id))) && (modal.value !== 'group' || p.assignable_to_group !== false) && (modal.value !== 'role' || p.assignable_to_role !== false)) })).filter(group => group.rows.length))
const modal = ref<'' | 'user' | 'grants' | 'role' | 'group' | 'member' | 'menu' | 'delegation' | 'identity'>('')
const selected = ref<User | AccessRole | Group | AccessMenu | null>(null)
const detail = ref<UserDetail | null>(null), scope = ref<Delegation | null>(null)
const form = reactive({ username: '', nickname: '', department_id: '', password: '', confirm_password: '', operator_password: '', account_type: 'employee', code: '', name: '', description: '', active: true, role_ids: [] as string[], permission_ids: [] as string[], group_ids: [] as string[], reason: '', confirmed: false, allow_create_admin: false, user_id: '', parent_id: '', kind: 'PAGE', component_key: '', external_url: '', icon: 'menu', sort: 0, hidden: false })
const delegationRoleCoverage = computed(() => roles.value.filter(r => form.role_ids.includes(r.id)).map(role => ({
  role,
  missing: permissions.value.filter(p => role.permission_ids.includes(p.id) && !form.permission_ids.includes(p.id)),
})))
const blockedDelegationRoles = computed(() => usableRoles.value.filter(r => r.permission_ids.some(id => {
  const p = permissions.value.find(p => p.id === id)
  return !p || p.is_system_management || p.code === 'user:create_admin'
})))
const delegationIncomplete = computed(() => modal.value === 'delegation' && (
  delegationRoleCoverage.value.some(row => row.missing.length) || blockedDelegationRoles.value.some(r => form.role_ids.includes(r.id))
))
function completeRoleScope() {
  const requiredIds = new Set(delegationRoleCoverage.value.flatMap(row => row.role.permission_ids))
  form.permission_ids = [...new Set([...form.permission_ids, ...permissions.value.filter(p => requiredIds.has(p.id) && !p.is_system_management && p.code !== 'user:create_admin').map(p => p.id)])]
}
let writeKey = crypto.randomUUID()
let loadVersion = 0
function message(caught: unknown) { return caught instanceof ApiError ? `${caught.message}${caught.code === 'VERSION_CONFLICT' ? '。请关闭窗口、刷新后重新编辑。' : ''}` : '请求未完成，请检查网络并刷新确认结果。' }
async function load() {
  const generation = ++loadVersion
  loading.value = true; error.value = ''
  try {
    const current = section.value
    const tasks: Promise<void>[] = []
    if (can('permission:list')) tasks.push(accessApi.permissions().then(x => { if (generation === loadVersion) permissions.value = x }))
    if (can('role:list')) tasks.push(accessApi.roles().then(x => { if (generation === loadVersion) roles.value = x }))
    if (can('group:list')) tasks.push(accessApi.groups().then(x => { if (generation === loadVersion) groups.value = x }))
    if (['users', 'delegation', 'groups'].includes(current) && can('user:list')) tasks.push(accessApi.users(page.value, search.value, active.value, current === 'delegation' ? 'admin' : '').then(x => { if (generation === loadVersion) { users.value = x.items; total.value = x.total } }))
    if (can('user:create') || can('user:update')) tasks.push(accessApi.departments().then(x => { if (generation === loadVersion) departments.value = x }))
    if (current === 'menus') tasks.push(accessApi.menus().then(x => { if (generation === loadVersion) { menus.value = x.items; components.value = x.components; if (x.permission_options) permissions.value = x.permission_options } }))
    await Promise.all(tasks)
    if (generation === loadVersion && current === 'create') reset()
  } catch (caught) { if (generation === loadVersion) error.value = message(caught) }
  finally { if (generation === loadVersion) loading.value = false }
}
function reset() {
  Object.assign(form, { username: '', nickname: '', department_id: departments.value[0]?.id || '', password: '', confirm_password: '', operator_password: '', account_type: 'employee', code: '', name: '', description: '', active: true, role_ids: [], permission_ids: [], group_ids: [], reason: '', confirmed: false, allow_create_admin: false, user_id: '', parent_id: '', kind: 'PAGE', component_key: '', external_url: '', icon: 'menu', sort: 0, hidden: false })
  error.value = ''; grantOptions.value = null; detail.value = null; scope.value = null; writeKey = crypto.randomUUID()
}
function close() { if (!busy.value) { modal.value = ''; selected.value = null; reset() } }
async function open(kind: typeof modal.value, row: typeof selected.value = null) {
  if (busy.value) return
  reset(); selected.value = row; modal.value = kind
  try {
    if (kind === 'user' && row) {
      const u = row as User; Object.assign(form, { nickname: u.nickname || '', department_id: u.department.id, active: u.is_active })
    } else if (kind === 'grants' && row) {
      detail.value = await accessApi.user(row.id)
      if (can('user:assign_role') && can('user:assign_permission')) grantOptions.value = await accessApi.grantOptions(row.id)
      else grantOptions.value = { role_ids: [], permission_ids: [], can_edit: false, reason: '当前账号只有查看权限，未获用户授权操作权限。' }
      Object.assign(form, { permission_ids: detail.value.grants.filter(p => p.editable).map(p => p.permission_id) })
    } else if (kind === 'delegation' && row) {
      scope.value = await accessApi.delegation(row.id); Object.assign(form, scope.value)
    } else if (['role', 'group', 'menu'].includes(kind) && row) {
      Object.assign(form, row, { role_ids: [...((row as Group).role_ids || [])], permission_ids: [...((row as AccessRole).permission_ids || [])], parent_id: (row as AccessMenu).parent_id || '', component_key: (row as AccessMenu).component_key || '', external_url: (row as AccessMenu).external_url || '' })
    } else if (kind === 'identity' && row) form.account_type = (row as User).account_type === 'admin' ? 'employee' : 'admin'
  } catch (caught) { error.value = message(caught) }
}
function componentChanged() {
  const required = components.value[form.component_key]?.permissions || []
  form.permission_ids = [...new Set([...form.permission_ids, ...permissions.value.filter(p => required.includes(p.code)).map(p => p.id)])]
}
function change() { return { expected_version: selected.value?.version || 1, reason: form.reason, confirmed: form.confirmed } }
async function submit() {
  if (busy.value || !canEditGrants.value) return
  if (delegationIncomplete.value) { error.value = '转授权范围不完整，请补齐所选角色权限，或取消包含系统管理权限的角色。'; return }
  const kind = modal.value || (section.value === 'create' ? 'create' : '')
  if (!kind) return
  busy.value = true; error.value = ''; notice.value = ''
  try {
    let method = 'POST', path = '', body: Record<string, unknown> = {}
    const row = selected.value
    if (kind === 'create') {
      path = '/users'; body = { username: form.username, nickname: form.nickname, department_id: form.department_id, password: form.password, confirm_password: form.confirm_password, account_type: form.account_type, confirmed: form.confirmed, ...(form.account_type === 'admin' ? { operator_password: form.operator_password } : {}) }
    } else if (kind === 'user' && row) {
      method = 'PATCH'; path = `/users/${row.id}`; body = { ...change(), nickname: form.nickname, department_id: form.department_id, is_active: form.active }
    } else if (kind === 'grants' && row) {
      method = 'PUT'; path = `/users/${row.id}/grants`; body = { ...change(), expected_version: detail.value?.user.version, permission_ids: form.permission_ids.filter(id => permissions.value.find(p => p.id === id)?.code !== 'user:create_admin') }
    } else if (kind === 'delegation' && row) {
      method = 'PUT'; path = `/delegations/${row.id}`; body = { ...change(), expected_version: scope.value?.version, role_ids: form.role_ids, permission_ids: form.permission_ids, group_ids: form.group_ids, operator_password: form.operator_password, allow_create_admin: form.allow_create_admin }
    } else if (kind === 'identity' && row) {
      method = 'PUT'; path = `/users/${row.id}/account-type`; body = { ...change(), account_type: form.account_type, operator_password: form.operator_password }
    } else if (kind === 'role' || kind === 'group') {
      const plural = kind === 'role' ? 'roles' : 'groups'
      path = `/${plural}${row ? `/${row.id}` : ''}`; method = row ? 'PATCH' : 'POST'
      body = { name: form.name, description: form.description, ...(kind === 'role' ? { permission_ids: form.permission_ids } : { role_ids: form.role_ids, permission_ids: form.permission_ids }), ...(row ? { ...change(), active: form.active } : { code: form.code }) }
    } else if (kind === 'member' && row) {
      const u = users.value.find(u => u.id === form.user_id)
      if (!u) throw new Error('请选择成员')
      path = `/groups/${row.id}/members`; body = { ...change(), user_id: u.id, expected_user_version: u.version, action: 'ADD' }
    } else if (kind === 'menu') {
      path = `/menus${row ? `/${row.id}` : ''}`; method = row ? 'PATCH' : 'POST'
      body = { name: form.name, parent_id: form.parent_id || null, kind: form.kind, component_key: form.kind === 'PAGE' ? form.component_key : null, external_url: form.kind === 'EXTERNAL' ? form.external_url : null, icon: form.icon, sort: form.sort, active: form.active, hidden: form.hidden, permission_ids: form.permission_ids, ...(row ? change() : {}) }
    }
    await accessApi.write(method, path, body, writeKey)
    modal.value = ''; selected.value = null; notice.value = '已保存，后续请求将按最新权限校验。'; reset()
    await auth.refreshAccess(); await load()
  } catch (caught) { error.value = message(caught) }
  finally { busy.value = false }
}
async function remove(kind: 'users' | 'roles' | 'groups' | 'menus', row: { id: string; version?: number; name?: string; username?: string }) {
  if (!window.confirm(`确认删除「${row.name || row.username}」？${kind === 'users' || kind === 'groups' ? '将停用其访问或授权关系，保留历史记录，页面不提供恢复。' : '此操作不能撤销。'}`)) return
  const reason = window.prompt('请填写删除原因（至少两个字）')
  if (!reason || reason.trim().length < 2) return
  busy.value = true; error.value = ''
  try { await accessApi.write('DELETE', `/${kind}/${row.id}`, { expected_version: row.version, reason: reason.trim(), confirmed: true }, crypto.randomUUID()); notice.value = '已删除。'; await load(); await auth.refreshAccess() }
  catch (caught) { error.value = message(caught) }
  finally { busy.value = false }
}
async function removeMember(group: Group, member: Group['members'][number]) {
  if (!window.confirm(`确认将 ${member.username} 移出 ${group.name}？其他授权来源会保留。`)) return
  busy.value = true; error.value = ''
  try { await accessApi.write('POST', `/groups/${group.id}/members`, { expected_version: group.version, expected_user_version: member.version, user_id: member.id, action: 'REMOVE', reason: '经确认移除组成员', confirmed: true }, crypto.randomUUID()); await load(); notice.value = '已移除该组来源。' }
  catch (caught) { error.value = message(caught) }
  finally { busy.value = false }
}
watch(() => route.name, () => { modal.value = ''; page.value = 1; search.value = ''; notice.value = ''; void load() })
onMounted(load)
</script>

<template>
  <div class="access-page">
    <header class="page-header">
      <div>
        <p class="overline">
          IDENTITY & ACCESS
        </p><h1>{{ titles[section] }}</h1><p>{{ descriptions[section] }}</p>
      </div><div class="access-actions">
        <button
          class="secondary-button"
          :disabled="loading || busy"
          @click="load"
        >
          刷新
        </button><RouterLink
          v-if="section === 'users' && can('user:create')"
          class="primary-button"
          to="/admin/access/create"
        >
          <Plus :size="16" />新建用户
        </RouterLink><button
          v-if="(['roles','groups'].includes(section) && superuser) || (section === 'menus' && can('menu:create'))"
          class="primary-button"
          :disabled="busy || loading"
          @click="open(({ roles: 'role', groups: 'group', menus: 'menu' } as const)[section as 'roles' | 'groups' | 'menus'])"
        >
          <Plus :size="16" />新增
        </button>
      </div>
    </header>
    <nav
      class="access-tabs"
      aria-label="权限管理"
    >
      <RouterLink
        v-if="can('user:list')"
        to="/admin/access/users"
      >
        <Users :size="16" />用户
      </RouterLink><RouterLink
        v-if="can('role:list')"
        to="/admin/access/roles"
      >
        <KeyRound :size="16" />角色
      </RouterLink><RouterLink
        v-if="can('permission:list')"
        to="/admin/access/permissions"
      >
        权限目录
      </RouterLink><RouterLink
        v-if="can('group:list')"
        to="/admin/access/groups"
      >
        组
      </RouterLink><RouterLink
        v-if="can('menu:list')"
        to="/admin/access/menus"
      >
        <Settings2 :size="16" />菜单
      </RouterLink><RouterLink
        v-if="superuser"
        to="/admin/access/delegation"
      >
        <ShieldCheck :size="16" />管理员委派
      </RouterLink>
    </nav>
    <p
      v-if="error && !modal"
      class="inline-error"
      role="alert"
    >
      {{ error }}
    </p><p
      v-if="notice"
      class="inline-success"
      role="status"
    >
      {{ notice }}
    </p>
    <p
      v-if="loading"
      class="panel-placeholder"
    >
      正在读取当前配置…
    </p>
    <template v-else-if="section === 'users' || section === 'delegation'">
      <aside
        v-if="section === 'delegation'"
        class="access-form-help"
      >
        <strong>管理员自己能用什么，与能授予员工什么，需要分别配置。</strong>
        <p>此处只配置转授权范围。管理员本人的页面和操作权限，请在“用户组”或“用户管理 → 权限及来源”设置。</p>
        <p>仅转授单项权限时，角色可以不选；通过组内角色管理成员时，所选角色包含的全部权限也必须纳入可授予范围。允许管理的组还需单独勾选。</p>
      </aside>
      <form
        class="access-search"
        @submit.prevent="page = 1; load()"
      >
        <label><Search :size="16" /><input
          v-model="search"
          aria-label="搜索用户名或昵称"
          placeholder="搜索用户名或昵称"
        ></label><select
          v-model="active"
          aria-label="账号状态"
        >
          <option value="">
            全部状态
          </option><option value="true">
            启用
          </option><option value="false">
            停用
          </option>
        </select><button class="secondary-button">
          查询
        </button>
      </form>
      <div class="access-table-wrap">
        <table class="access-table">
          <thead><tr><th>用户</th><th>部门 / 身份</th><th>角色</th><th>状态</th><th>操作</th></tr></thead><tbody>
            <tr
              v-for="user in users.filter(u => section !== 'delegation' || u.account_type === 'admin')"
              :key="user.id"
            >
              <td><strong>{{ user.nickname || user.username }}</strong><small>{{ user.username }}</small></td><td>{{ user.department.name }}<small>{{ ({ employee: '普通员工', admin: '管理员', super_admin: '超级管理员' })[user.account_type || 'employee'] }}</small></td><td>{{ user.roles.join(' / ') || '基础个人功能' }}</td><td><span class="permission-badge">{{ user.is_active ? '启用' : '停用' }}</span></td><td>
                <div class="access-actions">
                  <template v-if="section === 'delegation'">
                    <button
                      class="text-button"
                      :disabled="busy"
                      @click="open('delegation', user)"
                    >
                      设置委派范围
                    </button>
                  </template><template v-else>
                    <button
                      class="text-button"
                      @click="open('grants', user)"
                    >
                      权限及来源
                    </button><button
                      v-if="can('user:update') && user.account_type !== 'super_admin' && user.id !== auth.user.value?.id"
                      class="text-button"
                      @click="open('user', user)"
                    >
                      编辑 / 启停
                    </button><button
                      v-if="superuser && user.account_type !== 'super_admin'"
                      class="text-button"
                      @click="open('identity', user)"
                    >
                      变更身份
                    </button><button
                      v-if="can('user:delete') && user.account_type !== 'super_admin' && user.id !== auth.user.value?.id"
                      class="text-button danger-text"
                      :disabled="busy"
                      @click="remove('users', user)"
                    >
                      删除
                    </button>
                  </template>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <p
        v-if="!users.length"
        class="panel-placeholder"
      >
        暂无符合条件的用户。
      </p><div class="access-pagination">
        <span>共 {{ total }} 条 · 第 {{ page }} / {{ Math.max(1, Math.ceil(total / 10)) }} 页</span><button
          class="secondary-button"
          :disabled="page <= 1 || busy"
          @click="page--; load()"
        >
          上一页
        </button><button
          class="secondary-button"
          :disabled="page * 10 >= total || busy"
          @click="page++; load()"
        >
          下一页
        </button>
      </div>
    </template>
    <section
      v-else-if="section === 'permissions'"
      class="access-panel"
    >
      <div
        v-for="group in permissionGroups"
        :key="group.module"
        class="access-permission-module"
      >
        <h2>{{ group.module }}</h2><div
          v-for="p in group.rows"
          :key="p.id"
          class="access-permission-line"
        >
          <strong>{{ p.name }}</strong><code>{{ p.code }}</code><span>{{ p.is_system_management ? '系统管理 · 禁止授予普通员工' : '业务权限' }}</span><small v-if="p.dependencies.length">依赖：{{ p.dependencies.join('、') }}</small>
        </div>
      </div>
    </section>
    <div
      v-else-if="section === 'roles'"
      class="access-card-grid"
    >
      <article
        v-for="role in roles"
        :key="role.id"
        class="access-panel"
      >
        <header><KeyRound :size="20" /><h2>{{ role.name }}</h2><span class="permission-badge">{{ role.active ? '启用' : '停用' }}</span></header><code>{{ role.code }}</code><p>{{ role.description || (role.is_builtin ? '系统内置角色' : '自定义角色') }}</p><p>{{ role.permission_ids.length }} 项权限 · 版本 {{ role.version }}</p><div class="access-tags">
          <span
            v-for="id in role.permission_ids"
            :key="id"
          >{{ permissions.find(p => p.id === id)?.name }}</span>
        </div><footer>
          <button
            class="text-button"
            @click="open('role', role)"
          >
            {{ superuser ? '编辑权限 / 状态' : '查看权限' }}
          </button><button
            v-if="superuser && !role.is_builtin"
            class="text-button danger-text"
            :disabled="busy"
            @click="remove('roles', role)"
          >
            删除
          </button>
        </footer>
      </article>
    </div>
    <div
      v-else-if="section === 'groups'"
      class="access-card-grid"
    >
      <article
        v-for="group in groups"
        :key="group.id"
        class="access-panel"
      >
        <header>
          <Users :size="20" /><h2>{{ group.name }}</h2><span class="permission-badge">{{ group.active ? '启用' : '停用' }}</span><span
            v-if="group.legacy_role_code"
            class="permission-badge"
          >旧角色权限组</span>
        </header><code>{{ group.code }}</code><p>{{ group.description || '业务用户组' }}</p><div class="access-tags">
          <span
            v-for="id in group.permission_ids || []"
            :key="id"
          >{{ permissions.find(p => p.id === id)?.name || id }}</span>
        </div><div class="access-tags">
          <span
            v-for="id in group.role_ids"
            :key="id"
          >{{ roles.find(r => r.id === id)?.name || id }}</span>
        </div><h3>成员 {{ group.members.length }}</h3><ul class="access-member-list">
          <li
            v-for="member in group.members"
            :key="member.id"
          >
            <span>{{ member.username }}</span><button
              v-if="can('group:member:update') && member.editable"
              class="text-button danger-text"
              :disabled="busy"
              @click="removeMember(group, member)"
            >
              移出
            </button>
          </li>
        </ul><footer>
          <button
            v-if="can('group:member:update')"
            class="text-button"
            @click="open('member', group)"
          >
            添加成员
          </button><button
            v-if="superuser"
            class="text-button"
            @click="open('group', group)"
          >
            配置组权限 / 状态
          </button><button
            v-if="superuser"
            class="text-button danger-text"
            :disabled="busy"
            @click="remove('groups', group)"
          >
            删除
          </button>
        </footer>
      </article><p
        v-if="!groups.length"
        class="panel-placeholder"
      >
        暂无可管理的组。请由超级管理员创建或委派。
      </p>
    </div>
    <div
      v-else-if="section === 'menus'"
      class="access-table-wrap"
    >
      <table class="access-table">
        <thead><tr><th>菜单</th><th>类型 / 父目录</th><th>路径</th><th>显示 / 排序</th><th>操作</th></tr></thead><tbody>
          <tr
            v-for="menu in menus"
            :key="menu.id"
          >
            <td><strong>{{ menu.name }}</strong><small>{{ (menu.permission_ids || []).map(id => permissions.find(p => p.id === id)?.code).join(' + ') || '登录可用' }}</small></td><td>{{ menu.kind }}<small>{{ menus.find(m => m.id === menu.parent_id)?.name || '顶层' }}</small></td><td>{{ menu.path || menu.external_url || '—' }}</td><td>{{ !menu.active ? '停用' : menu.hidden ? '隐藏' : '显示' }} · {{ menu.sort }}</td><td>
              <button
                class="text-button"
                @click="open('menu', menu)"
              >
                {{ can('menu:update') ? '编辑' : '查看' }}
              </button><button
                v-if="can('menu:delete')"
                class="text-button danger-text"
                :disabled="busy"
                @click="remove('menus', menu)"
              >
                删除
              </button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <form
      v-else-if="section === 'create'"
      class="access-panel access-form"
      @submit.prevent="submit"
    >
      <h2>创建账号</h2><label>用户名<input
        v-model="form.username"
        required
        pattern="[a-zA-Z][a-zA-Z0-9_.-]{2,63}"
        autocomplete="off"
      ></label><label>昵称<input
        v-model="form.nickname"
        maxlength="100"
      ></label><label>所属部门<select
        v-model="form.department_id"
        required
      ><option
        v-for="d in departments"
        :key="d.id"
        :value="d.id"
      >{{ d.name }}</option></select></label><label>管理身份<select v-model="form.account_type"><option value="employee">普通员工</option><option
        v-if="can('user:create_admin')"
        value="admin"
      >管理员</option></select></label><label>初始密码<input
        v-model="form.password"
        type="password"
        required
        minlength="12"
        maxlength="128"
        autocomplete="new-password"
      ></label><label>确认初始密码<input
        v-model="form.confirm_password"
        type="password"
        required
        minlength="12"
        autocomplete="new-password"
      ></label><label v-if="form.account_type === 'admin'">操作人当前密码<input
        v-model="form.operator_password"
        type="password"
        required
        autocomplete="current-password"
      ></label><p class="access-form-help">
        新管理员仅获得“创建普通员工”的基础能力，委派范围为空。初始密码请通过已核验的渠道交付。
      </p><label class="access-check"><input
        v-model="form.confirmed"
        type="checkbox"
        required
      >已核对目标账号及管理身份</label><button
        class="primary-button"
        :disabled="busy || !form.confirmed"
      >
        {{ busy ? '正在创建…' : '创建账号' }}
      </button>
    </form>
    <div
      v-if="modal"
      class="access-modal-backdrop"
      @click.self="close"
    >
      <section
        class="access-modal"
        role="dialog"
        aria-modal="true"
        :aria-label="({ user: '编辑用户', grants: '权限及来源', role: '角色配置', group: '组配置', member: '添加成员', menu: '菜单配置', delegation: '管理员委派范围', identity: '变更管理身份' })[modal]"
      >
        <header>
          <div>
            <p class="overline">
              ACCESS CONTROL
            </p><h2>{{ ({ user: '编辑用户', grants: '权限及来源', role: '角色配置', group: '组配置', member: '添加成员', menu: '菜单配置', delegation: '管理员委派范围', identity: '变更管理身份' })[modal] }}</h2><p>{{ selected && ('username' in selected ? selected.username : selected.name) }}</p>
          </div><button
            class="icon-button"
            aria-label="关闭窗口"
            :disabled="busy"
            @click="close"
          >
            ×
          </button>
        </header>
        <p
          v-if="error"
          class="inline-error"
          role="alert"
        >
          {{ error }}
        </p>
        <form
          class="access-form"
          @submit.prevent="submit"
        >
          <template v-if="modal === 'user'">
            <label>昵称<input
              v-model="form.nickname"
              maxlength="100"
            ></label><label>部门<select v-model="form.department_id"><option
              v-for="d in departments"
              :key="d.id"
              :value="d.id"
            >{{ d.name }}</option></select></label><label class="access-check"><input
              v-model="form.active"
              type="checkbox"
            >启用账号（停用后旧登录状态失效）</label>
          </template>
          <template v-if="modal === 'identity'">
            <p class="access-form-help">
              提升管理员会添加基础创建能力；降级会移除本人系统管理授权、委派范围和管理组来源。其曾给他人的授权保留。
            </p><label>目标身份<select v-model="form.account_type"><option value="employee">普通员工</option><option value="admin">管理员</option></select></label>
          </template>
          <template v-if="modal === 'role' || modal === 'group'">
            <label>编码<input
              v-model="form.code"
              required
              :disabled="Boolean(selected)"
              pattern="[A-Za-z][A-Za-z0-9_-]{1,31}"
            ></label><label>名称<input
              v-model="form.name"
              required
              maxlength="100"
            ></label><label>说明<textarea
              v-model="form.description"
              maxlength="1000"
            /></label><label
              v-if="selected"
              class="access-check"
            ><input
              v-model="form.active"
              type="checkbox"
              :disabled="!superuser"
            >启用（停用后立即停止贡献权限）</label>
          </template>
          <template v-if="modal === 'menu'">
            <label>名称<input
              v-model="form.name"
              required
              maxlength="100"
            ></label><label>类型<select
              v-model="form.kind"
              aria-label="菜单类型"
              :disabled="!canEditMenu"
            ><option value="DIRECTORY">目录</option><option value="PAGE">站内页面</option><option value="EXTERNAL">外链</option></select></label><label>父目录<select
              v-model="form.parent_id"
              aria-label="父目录"
              :disabled="!canEditMenu"
            ><option value="">顶层</option><option
              v-for="m in menus.filter(m => m.kind === 'DIRECTORY' && m.id !== selected?.id)"
              :key="m.id"
              :value="m.id"
            >{{ m.name }}</option></select></label><label v-if="form.kind === 'PAGE'">已有页面<select
              v-model="form.component_key"
              aria-label="已有页面"
              required
              :disabled="!canEditMenu"
              @change="componentChanged"
            ><option value="">请选择</option><option
              v-for="(value, key) in components"
              :key="key"
              :value="key"
            >{{ value.name }} · {{ value.path }}</option></select></label><label v-if="form.kind === 'EXTERNAL'">链接<input
              v-model="form.external_url"
              type="url"
              required
            ></label><label>排序<input
              v-model.number="form.sort"
              type="number"
              min="-10000"
              max="10000"
              required
            ></label><label class="access-check"><input
              v-model="form.active"
              type="checkbox"
            >启用入口</label><label class="access-check"><input
              v-model="form.hidden"
              type="checkbox"
            >在导航中隐藏</label>
          </template>
          <template v-if="modal === 'member'">
            <div class="access-search">
              <input
                v-model="search"
                aria-label="搜索候选成员"
                placeholder="输入用户名查找成员"
              ><button
                type="button"
                class="secondary-button"
                @click="page = 1; load()"
              >
                查找成员
              </button><button
                type="button"
                class="secondary-button"
                :disabled="page <= 1"
                @click="page--; load()"
              >
                上一页
              </button><button
                type="button"
                class="secondary-button"
                :disabled="page * 10 >= total"
                @click="page++; load()"
              >
                下一页
              </button>
            </div>
            <label>选择当前页用户<select
              v-model="form.user_id"
              aria-label="选择当前页用户"
              required
            ><option value="">请选择</option><option
              v-for="u in users.filter(u => u.account_type !== 'super_admin' && !(selected as Group)?.members.some(m => m.id === u.id))"
              :key="u.id"
              :value="u.id"
            >{{ u.username }}</option></select></label><p class="access-form-help">
              候选来自用户列表当前页。后端会重新检查目标、组范围及委派范围。
            </p>
          </template>
          <p
            v-if="modal === 'grants' && grantOptions?.reason"
            class="access-form-help"
            role="status"
          >
            {{ grantOptions.reason }}
          </p>
          <template v-if="modal === 'grants' && detail">
            <h3>所属组与继承权限</h3><p
              v-for="r in detail.roles"
              :key="r.id"
            >
              {{ r.name }} · 来自组：{{ r.group_name || '用户组' }}（在用户组中维护）
            </p><p
              v-for="g in detail.groups"
              :key="g.id"
            >
              组：{{ g.name }} · {{ g.active ? '启用' : '停用' }}（成员由用户组页面维护）
            </p><AccessSources :sources="detail.sources" />
          </template>

          <aside
            v-if="modal === 'delegation'"
            class="access-form-help"
          >
            <strong>如何配置转授权范围</strong>
            <p>1. 勾选允许该管理员授予普通员工的业务权限。此操作不会把这些权限授予管理员本人。</p>
            <p>2. 需要通过组内角色维护成员时，再选择可转授的角色，并补齐角色包含的全部权限；只授予单项权限时可不选角色。</p>
            <p>3. 勾选允许维护成员的组。管理员还须拥有用户管理、授权或组成员维护等实际操作权限。</p>
            <p>例：允许转授“采购审批人”，需包含知识库访问、本人采购申请、查看库存、处理分配给本人的审批四项权限。</p>
          </aside>

          <fieldset
            v-if="['grants','group','role','menu','delegation'].includes(modal)"
            :disabled="modal === 'grants' ? !can('user:assign_permission') : modal === 'menu' ? !canEditMenu : !superuser"
          >
            <legend>{{ modal === 'delegation' ? '可授予员工的权限范围（包含所选角色全部权限）' : modal === 'group' ? '组权限（成员自动继承）' : modal === 'grants' ? '个人额外权限（独立于组）' : '权限' }}</legend><div
              v-for="group in displayedPermissionGroups"
              :key="group.module"
              class="access-permission-module"
            >
              <h3>{{ group.module }}</h3><div class="access-options">
                <label
                  v-for="p in group.rows"
                  :key="p.id"
                  class="access-check"
                ><input
                  v-model="form.permission_ids"
                  type="checkbox"
                  :value="p.id"
                  :disabled="p.code === 'user:create_admin' || (modal === 'grants' && detail?.user.account_type === 'employee' && p.is_system_management)"
                ><span>{{ p.name }}<small>{{ p.code }}</small><small v-if="p.dependencies.length">依赖 {{ p.dependencies.join('、') }}</small></span></label>
              </div>
            </div>
          </fieldset>
          <component
            :is="modal === 'group' ? 'details' : 'div'"
            v-if="['group','delegation'].includes(modal)"
            class="access-legacy-roles"
          >
            <summary v-if="modal === 'group'">
              组内角色（兼容已有权限组合）
            </summary>
            <fieldset
              v-if="['group','delegation'].includes(modal)"
              :disabled="!superuser"
            >
              <legend>{{ modal === 'delegation' ? '可转授的组内角色（可选）' : modal === 'group' ? '组内角色（兼容已有权限组合）' : '兼容角色（可选）' }}</legend><div class="access-options">
                <label
                  v-for="r in usableRoles"
                  :key="r.id"
                  class="access-check"
                ><input
                  v-model="form.role_ids"
                  type="checkbox"
                  :value="r.id"
                  :disabled="modal === 'delegation' && blockedDelegationRoles.some(row => row.id === r.id) && !form.role_ids.includes(r.id)"
                >{{ r.name }}<small>{{ r.code }}</small><small v-if="modal === 'delegation' && blockedDelegationRoles.some(row => row.id === r.id)">包含系统管理权限，不能转授普通员工；如已选择请取消。</small></label>
              </div>
            </fieldset>
          </component>
          <template v-if="modal === 'delegation'">
            <div
              v-if="delegationIncomplete"
              class="access-form-help"
              role="status"
              aria-label="转授权缺项"
            >
              <strong>尚未覆盖所选角色的全部权限</strong>
              <p
                v-for="row in delegationRoleCoverage.filter(row => row.missing.length)"
                :key="row.role.id"
              >
                {{ row.role.name }}缺少：{{ row.missing.map(p => `${p.name}（${p.code}）`).join('、') }}
              </p>
              <p>如果不需要转授该角色，请取消勾选；补齐只更新当前表单，核对后保存才会生效。</p>
              <button
                type="button"
                class="secondary-button"
                :disabled="blockedDelegationRoles.some(r => form.role_ids.includes(r.id))"
                @click="completeRoleScope"
              >
                补齐所选角色权限
              </button>
            </div>
            <fieldset>
              <legend>允许管理的用户组</legend><div class="access-options">
                <label
                  v-for="g in groups"
                  :key="g.id"
                  class="access-check"
                ><input
                  v-model="form.group_ids"
                  type="checkbox"
                  :value="g.id"
                >{{ g.name }}</label>
              </div>
            </fieldset><label class="access-check"><input
              v-model="form.allow_create_admin"
              type="checkbox"
            >允许创建新管理员（仅新建，不包含维护其他管理员）</label>
          </template>
          <label v-if="modal === 'delegation' || modal === 'identity'">操作人当前密码<input
            v-model="form.operator_password"
            type="password"
            required
            autocomplete="current-password"
          ></label>
          <template v-if="!(modal === 'role' && !superuser) && !(modal === 'menu' && !canEditMenu)">
            <label v-if="selected">修改原因<textarea
              v-model="form.reason"
              required
              minlength="2"
              maxlength="500"
            /></label><label
              v-if="selected"
              class="access-check"
            ><input
              v-model="form.confirmed"
              type="checkbox"
              required
            >已核对目标及影响，确认保存</label><footer>
              <button
                class="secondary-button"
                type="button"
                :disabled="busy"
                @click="close"
              >
                取消
              </button><button
                class="primary-button"
                :disabled="busy || !canEditGrants || delegationIncomplete || (Boolean(selected) && !form.confirmed)"
              >
                {{ busy ? '正在保存…' : '保存' }}
              </button>
            </footer>
          </template>
        </form>
      </section>
    </div>
  </div>
</template>
