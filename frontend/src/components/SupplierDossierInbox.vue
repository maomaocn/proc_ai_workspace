<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { auth } from '../auth/store'
import { api, ApiError } from '../api/client'
import type { SupplierDossier } from '../api/types'
import SupplierDossierReview from './SupplierDossierReview.vue'
const canReview = computed(() => auth.user.value?.permissions ? auth.user.value.permissions.includes("supplier:manage") : true)
const emit = defineEmits<{ changed: [] }>()
const route = useRoute(), items = ref<SupplierDossier[]>([]), selected = ref<SupplierDossier | null>(null)
const error = ref(''), notice = ref(''), loading = ref(false), status = ref('PENDING'), page = ref(1), total = ref(0)
let generation = 0, disposed = false
async function load() {
  const current=++generation; loading.value=true
  try { const result=await api.supplierDossiers(status.value,page.value);if(current!==generation || disposed)return;items.value=result.items;total.value=result.total;error.value='' }
  catch(caught){if(current===generation&&!disposed)error.value=caught instanceof ApiError?caught.message:'待核对档案加载失败'}
  finally{if(current===generation&&!disposed)loading.value=false}
}
async function openFromRoute(){
  const id=typeof route.query.draft==='string'?route.query.draft:''
  if(!id)return
  try{const draft=await api.supplierDossier(id);if(!disposed&&route.query.draft===id){if(draft.status==='PENDING' && canReview.value)selected.value=draft;else notice.value='该档案已处理或来源已更新，请查看最新记录。'}}
  catch(caught){error.value=caught instanceof ApiError?caught.message:'档案读取失败'}
}
function complete(draft:SupplierDossier){selected.value=null;notice.value=draft.status==='CONFIRMED'?'档案已确认关联，请重新生成采购分析，三家筛选将使用已确认的关联。':'已记录不采纳结果。';void load();emit('changed')}
watch(status,()=>{page.value=1;void load()})
watch(()=>route.query.draft,openFromRoute)
onMounted(()=>{void load();void openFromRoute()})
onUnmounted(()=>{disposed=true;generation++})
</script>
<template>
  <section
    class="report-checks supplier-dossier-inbox"
    aria-label="供应商待核对档案列表"
  >
    <div class="panel-heading">
      <div><h2>从知识库提取的待核对档案</h2><p>仅显示你有权查看来源的资料，未核对的档案不会自动进入正式三家名单。</p></div><button
        class="secondary-button"
        type="button"
        :disabled="loading"
        @click="load"
      >
        刷新待核对档案
      </button>
    </div>
    <RouterLink to="/knowledge">
      去知识库上传供应商资料
    </RouterLink>
    <label><span>核对状态</span><select v-model="status"><option value="PENDING">待核对</option><option value="CONFIRMED">已确认关联</option><option value="REJECTED">未采纳</option></select></label>
    <p
      v-if="error"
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
    <p v-if="loading">
      正在读取档案…
    </p><p v-else-if="!items.length">
      暂无当前状态的档案。私有资料需由知识库所有者授权你查看，提取完成后可点击刷新。
    </p>
    <div
      v-else
      class="business-table-wrap"
    >
      <table class="business-table">
        <thead><tr><th>原文供应商</th><th>来源</th><th>状态</th><th>操作</th></tr></thead><tbody>
          <tr
            v-for="item in items"
            :key="item.id"
          >
            <td><strong>{{ item.proposed.name }}</strong><small>{{ item.demo_data?'TEST虚构资料':'待人工核对' }}</small></td><td>{{ item.filename }}</td><td>{{ {PENDING:'待核对',CONFIRMED:'已确认关联',REJECTED:'未采纳',STALE:'来源已更新'}[item.status] }}<small>{{ item.supplier_name }}</small></td><td>
              <button
                v-if="item.status==='PENDING' && canReview"
                type="button"
                class="secondary-button"
                @click="selected=item"
              >
                核对并关联
              </button><RouterLink
                v-else
                :to="{name:'knowledge-document',params:{documentId:item.document_id}}"
              >
                查看来源
              </RouterLink>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
    <div
      v-if="total>20"
      class="header-actions"
    >
      <button
        class="secondary-button"
        type="button"
        :disabled="page<=1||loading"
        @click="page--;load()"
      >
        上一页
      </button><span>第{{ page }}页 · 共{{ total }}条</span><button
        class="secondary-button"
        type="button"
        :disabled="page*20>=total||loading"
        @click="page++;load()"
      >
        下一页
      </button>
    </div>
    <SupplierDossierReview
      v-if="selected"
      :key="selected.id"
      :draft="selected"
      @close="selected=null"
      @complete="complete"
    />
  </section>
</template>
