<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { api, ApiError } from '../api/client'
import type { Supplier, SupplierDossier, InventoryItem, SupplierDossierConfirmation } from '../api/types'

const props = defineProps<{ draft: SupplierDossier }>()
const emit = defineEmits<{ close: []; complete: [value: SupplierDossier] }>()
const action = ref<'LINK'|'CREATE'>('CREATE'), supplierId = ref(''), query = ref(props.draft.proposed.name)
const suppliers = ref<Supplier[]>([]), inventory = ref<InventoryItem[]>([])
const saving = ref(false), searching = ref(false), error = ref(''), denied = ref(false)
const profile = reactive({ name: props.draft.proposed.name, credit_code: props.draft.proposed.credit_code || '', contact: props.draft.proposed.contact || '', phone: props.draft.proposed.phone || '', email: props.draft.proposed.email || '', address: props.draft.proposed.address || '', categories: (props.draft.proposed.categories || []).join('、'), notes: props.draft.proposed.notes || '' })
const demo = ref(props.draft.demo_data), identityChecked = ref(false), comment = ref(''), addQuote = ref(false)
function localTime(date: Date) { return new Date(date.getTime() - date.getTimezoneOffset()*60000).toISOString().slice(0,16) }
const quote = reactive({ inventory_item_id: '', unit_price: props.draft.proposed.facts.price?.value || '', available_qty: props.draft.proposed.facts.stock?.value || '', specification: '', terms: '', quoted_at: localTime(new Date()), valid_until: localTime(new Date(Date.now()+86400000)), confirmed: false })
const activeItem = computed(() => inventory.value.find(row => row.id === quote.inventory_item_id))
const ready = computed(() => identityChecked.value && comment.value.trim().length >= 2 && profile.name.trim().length >= 2 && (action.value === 'CREATE' || !!supplierId.value))
const fieldLabels: Record<string,string> = {price:'人民币单价',stock:'记载可供数量',delivery:'工作日交期',warranty:'保修年数'}
async function search() {
  if (searching.value) return
  searching.value = true
  try { suppliers.value = (await api.suppliers(query.value)).items.filter(row => row.active) }
  catch (caught) { error.value = caught instanceof ApiError ? caught.message : '供应商搜索失败' }
  finally { searching.value = false }
}
function choose() {
  const selected = suppliers.value.find(row => row.id === supplierId.value)
  if (!selected) return
  if (props.draft.demo_data && !selected.demo_data) { error.value='TEST来源请选择DEMO供应商，或新建测试档案。'; supplierId.value='';demo.value=true;return }
  profile.name = selected.name; profile.credit_code = selected.credit_code || profile.credit_code
  demo.value = selected.demo_data
}
async function finish(reject = false) {
  if (saving.value || (!reject && !ready.value) || (reject && comment.value.trim().length < 2)) return
  saving.value = true; error.value = ''
  try {
    let result: SupplierDossier
    if (reject) result = await api.rejectSupplierDossier(props.draft.id, props.draft.version, comment.value.trim())
    else {
      const body: SupplierDossierConfirmation = {version:props.draft.version,action:action.value,supplier_id:action.value === 'LINK' ? supplierId.value : null,
        profile:{...profile,credit_code:profile.credit_code.trim().toUpperCase() || null,categories:profile.categories.split(/[,，、\n]/).map(v=>v.trim()).filter(Boolean)}, demo_data:demo.value,confirmed_identity:identityChecked.value,review_comment:comment.value.trim(),
        quote:addQuote.value ? {...quote,available_qty:Number(quote.available_qty),currency:'CNY',quoted_at:new Date(quote.quoted_at).toISOString(),valid_until:demo.value ? null : new Date(quote.valid_until).toISOString()} : null}
      result = await api.confirmSupplierDossier(props.draft.id,body)
    }
    emit('complete', result)
  } catch (caught) { error.value = caught instanceof ApiError ? caught.message : '核对保存失败，请检查字段后重试'; denied.value = caught instanceof ApiError && [401,403,404].includes(caught.status) }
  finally { saving.value = false }
}
onMounted(async () => {
  await search()
  const exact = suppliers.value.find(row=>row.name===props.draft.proposed.name)
  if (exact) { action.value='LINK';supplierId.value=exact.id;choose() }
  try { inventory.value=(await api.inventoryItems()).items.filter(row=>row.active) }
  catch { error.value='库存目录读取失败，可先确认档案，稍后在供应商页面登记报价。' }
})
</script>

<template>
  <Teleport to="body">
    <div
      class="dialog-backdrop"
      @click.self="!saving && emit('close')"
    >
      <section
        class="submit-dialog supplier-review-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="supplier-review-title"
      >
        <div class="panel-heading">
          <h2 id="supplier-review-title">
            核对供应商档案
          </h2><button
            class="secondary-button"
            type="button"
            :disabled="saving"
            @click="emit('close')"
          >
            关闭
          </button>
        </div>
        <p
          v-if="error"
          class="inline-error"
          role="alert"
        >
          {{ error }}
        </p>
        <template v-if="!denied">
          <p>原文名称：<strong>{{ draft.proposed.name }}</strong> · {{ draft.demo_data ? 'TEST虚构资料' : '待核对资料' }}</p>
          <details>
            <summary>查看提取值和原文出处</summary>
            <ul>
              <li
                v-for="(fact,key) in draft.proposed.facts"
                :key="key"
              >
                {{ fieldLabels[key] || key }}：{{ fact.value }} · {{ fact.excerpt }}
              </li>
            </ul>
            <article
              v-for="source in draft.evidence"
              :key="source.source_id"
            >
              <RouterLink
                :to="{name:'knowledge-document',params:{documentId:source.document_id},query:{chunk:source.chunk_id}}"
                target="_blank"
              >
                {{ source.filename }} · {{ source.page_number ? `第${source.page_number}页` : '原文片段' }}
              </RouterLink><p class="source-excerpt">
                {{ source.excerpt }}
              </p>
            </article>
          </details>
          <form
            class="business-form"
            @submit.prevent="finish(false)"
          >
            <fieldset :disabled="saving">
              <legend>确认供应商身份</legend>
              <label><span>处理方式</span><select
                v-model="action"
                aria-label="处理方式"
              ><option value="LINK">关联已有供应商</option><option value="CREATE">新建供应商档案</option></select></label>
              <div
                v-if="action === 'LINK'"
                class="dossier-link-search"
              >
                <label><span>搜索已有供应商</span><input
                  v-model.trim="query"
                  maxlength="160"
                ></label><button
                  class="secondary-button"
                  type="button"
                  :disabled="searching"
                  @click="search"
                >
                  搜索
                </button>
                <label><span>关联供应商</span><select
                  v-model="supplierId"
                  aria-label="关联供应商"
                  required
                  @change="choose"
                ><option value="">请选择</option><option
                  v-for="supplier in suppliers"
                  :key="supplier.id"
                  :value="supplier.id"
                >{{ supplier.name }}{{ supplier.demo_data ? '（DEMO）' : '' }}</option></select></label>
              </div>
              <label><span>核对后的登记全称</span><input
                v-model.trim="profile.name"
                required
                minlength="2"
                maxlength="160"
              ></label>
              <label><span>统一社会信用代码（可留空待补）</span><input
                v-model.trim="profile.credit_code"
                pattern="[A-Za-z0-9]{18}"
                maxlength="18"
              ></label>
              <label><span>联系人</span><input
                v-model.trim="profile.contact"
                maxlength="100"
              ></label><label><span>联系电话</span><input
                v-model.trim="profile.phone"
                maxlength="80"
              ></label>
              <label><span>邮箱</span><input
                v-model.trim="profile.email"
                maxlength="160"
              ></label><label><span>地址</span><input
                v-model.trim="profile.address"
                maxlength="500"
              ></label>
              <label><span>供货品类（顿号或逗号分隔）</span><input v-model="profile.categories"></label><label><span>档案备注</span><textarea
                v-model="profile.notes"
                maxlength="1000"
                rows="2"
              /></label>
              <label class="report-review-confirmation"><input
                v-model="demo"
                type="checkbox"
                :disabled="draft.demo_data"
              >测试供应商 / DEMO资料</label>
              <label><span>核对依据或修正说明</span><textarea
                v-model="comment"
                required
                minlength="2"
                maxlength="1000"
                rows="2"
                placeholder="说明主体、别名或资料核对依据"
              /></label>
              <label class="report-review-confirmation"><input
                v-model="identityChecked"
                type="checkbox"
              >我已核对供应商主体、联系信息和原文出处</label>
              <label class="report-review-confirmation"><input
                v-model="addQuote"
                type="checkbox"
              >同时核对并登记本次报价</label>
              <div
                v-if="addQuote"
                class="dossier-quote-fields"
              >
                <label><span>对应库存商品</span><select
                  v-model="quote.inventory_item_id"
                  aria-label="对应库存商品"
                  required
                  @change="quote.specification = activeItem?.model || ''"
                ><option value="">请选择并核对规格</option><option
                  v-for="item in inventory"
                  :key="item.id"
                  :value="item.id"
                >{{ item.sku }} · {{ item.model }} · 当前可用{{ item.available_qty }}</option></select></label>
                <label><span>已核对可供数量</span><input
                  v-model="quote.available_qty"
                  type="number"
                  min="0"
                  max="1000000"
                  step="1"
                  required
                ></label>
                <label><span>已核对人民币单价（元）</span><input
                  v-model="quote.unit_price"
                  type="number"
                  min="0.01"
                  step="0.01"
                  required
                ></label>
                <label><span>型号与配置</span><input
                  v-model.trim="quote.specification"
                  maxlength="1000"
                  required
                ></label><label><span>税运、交期与适用条件</span><textarea
                  v-model.trim="quote.terms"
                  maxlength="1500"
                  required
                  rows="2"
                /></label>
                <label><span>报价时间</span><input
                  v-model="quote.quoted_at"
                  type="datetime-local"
                  required
                ></label><label v-if="!demo"><span>报价有效期</span><input
                  v-model="quote.valid_until"
                  type="datetime-local"
                  required
                ></label>
                <label class="report-review-confirmation"><input
                  v-model="quote.confirmed"
                  type="checkbox"
                  required
                >已核对人民币币种、单价、规格、数量和交易条件</label>
                <p>报价将记为{{ demo ? 'DEMO测试报价' : '有原文关联的人工确认报价' }}，库存目录数量不会自动改写。</p>
              </div>
            </fieldset>
            <p>确认后档案及选填报价登记到供应商业务台账，原文继续按知识库权限查看。关联时保留已有档案内容，新的核对信息保存在本次记录中。</p>
            <div class="dialog-actions">
              <button
                class="secondary-button"
                type="button"
                :disabled="saving || comment.trim().length < 2"
                @click="finish(true)"
              >
                不采纳本条提取
              </button><button
                class="primary-button"
                type="submit"
                :disabled="saving || !ready"
              >
                {{ saving ? '保存中' : '确认并关联供应商' }}
              </button>
            </div>
          </form>
        </template>
      </section>
    </div>
  </Teleport>
</template>
