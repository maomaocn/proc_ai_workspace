<script setup lang="ts">
import type { AccessSource } from '../api/access'
defineProps<{ sources: AccessSource[] }>()
const names: Record<string, string> = { DIRECT_ROLE: '直接角色', GROUP_ROLE: '组内角色权限', GROUP_PERMISSION: '用户组权限', USER_PERMISSION: '单独授权', PROTECTED_IDENTITY: '受保护管理身份' }
</script>

<template>
  <div class="access-source-list">
    <details
      v-for="source in sources"
      :key="source.code"
    >
      <summary><strong>{{ source.name }}</strong><code>{{ source.code }}</code><span :class="['status-badge', source.effective ? 'success' : '']">{{ source.effective ? '生效' : source.reason }}</span></summary>
      <p
        v-for="(origin, index) in source.sources"
        :key="index"
      >
        {{ names[origin.kind] || origin.kind }}<span v-if="origin.group"> · {{ origin.group }}</span><span v-if="origin.role"> · {{ origin.role }}</span> · {{ origin.enabled ? '启用' : '已停用' }}<small v-if="origin.grantor_id">授权人编号：{{ origin.grantor_id }}</small>
      </p>
    </details>
    <p
      v-if="!sources.length"
      class="panel-placeholder"
    >
      暂无额外权限来源，仍可使用基本个人功能。
    </p>
  </div>
</template>
