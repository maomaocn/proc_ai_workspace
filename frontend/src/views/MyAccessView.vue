<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { accessApi, type MyAccess } from '../api/access'
import AccessSources from '../components/AccessSources.vue'
const data = ref<MyAccess | null>(null)
const error = ref('')
const loading = ref(false)
async function load() {
  loading.value = true; error.value = ''
  try { data.value = await accessApi.me() }
  catch { error.value = '当前权限读取失败，请重试。' }
  finally { loading.value = false }
}
onMounted(load)
</script>

<template>
  <div class="access-page">
    <header class="page-header">
      <div>
        <p class="overline">
          MY ACCESS
        </p><h1>我的权限</h1><p>查看当前有效权限、授权来源和可访问的页面。</p>
      </div><button
        class="secondary-button"
        :disabled="loading"
        @click="load"
      >
        刷新当前权限
      </button>
    </header>
    <p
      v-if="error"
      class="inline-error"
      role="alert"
    >
      {{ error }}
    </p>
    <template v-if="data">
      <section class="access-panel">
        <h2>{{ data.user.nickname || data.user.username }}</h2><p>{{ data.user.department.name }} · {{ ({ employee: '普通员工', admin: '管理员', super_admin: '超级管理员' })[data.user.account_type || 'employee'] }}</p><p>{{ data.permissions.length }} 项权限当前生效。角色由用户组继承，个人额外权限独立保留。</p>
      </section>
      <section class="access-panel">
        <h2>权限及来源</h2><AccessSources :sources="data.sources" />
      </section>
      <section class="access-panel">
        <h2>可访问入口</h2><div class="access-links">
          <RouterLink
            v-for="menu in data.menus.filter(x => x.kind === 'PAGE' && x.path)"
            :key="menu.id"
            :to="menu.path!"
          >
            {{ menu.name }}
          </RouterLink>
        </div>
      </section>
    </template>
  </div>
</template>
