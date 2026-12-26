<script setup lang="ts">
import { BadgeDollarSign, Plus, Power } from "@lucide/vue"
import { computed, onMounted, reactive, ref, watch } from "vue"

import { auth } from "../auth/store"
import { api, ApiError } from "../api/client"
import { quoteSourceLabels, type QuoteSource, type InventoryItem, type Supplier, type SupplierQuote, type SupplierBackground } from "../api/types"
import MoneyDisplay from "../components/MoneyDisplay.vue"
import SupplierDossierInbox from '../components/SupplierDossierInbox.vue'

const canManage = computed(() => auth.user.value?.permissions ? auth.user.value.permissions.includes("supplier:manage") : Boolean(auth.user.value?.roles.some(r => ["ADMIN", "PROCUREMENT"].includes(r))))
const suppliers = ref<Supplier[]>([])
const quotes = ref<SupplierQuote[]>([])
const inventory = ref<InventoryItem[]>([])
const loading = ref(true)
const saving = ref(false)
const error = ref("")
const success = ref("")
const supplierForm = reactive({ name: "", active: true, demo_data: false })
const dossierSupplier = ref<Supplier | null>(null)
const dossier = reactive<SupplierBackground>({ registration: null, operating_status: null, qualifications: null, performance: null, legal_risks: null, source_reference: "", checked_at: new Date().toISOString(), manually_verified: false })
function editDossier(item: Supplier) {
  dossierSupplier.value = item
  Object.assign(dossier, { registration: null, operating_status: null, qualifications: null, performance: null, legal_risks: null, source_reference: "", checked_at: new Date().toISOString(), manually_verified: false }, item.background || {})
}
async function saveDossier() {
  if (!dossierSupplier.value || !dossier.source_reference.trim() || saving.value) return
  saving.value = true
  error.value = ""
  try {
    await api.updateSupplier(dossierSupplier.value.id, { background: { ...dossier, operating_status: dossier.operating_status?.trim() || null, checked_at: new Date().toISOString() } })
    dossierSupplier.value = null
    success.value = "供应商背景资料已保存，后续分析将引用这些资料及核验状态。"
    await load()
  } catch (caught) { error.value = caught instanceof ApiError ? caught.message : "背景资料保存失败" }
  finally { saving.value = false }
}
function localDateTime(date: Date) { return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16) }
const quoteForm = reactive({ supplier_id: "", inventory_item_id: "", unit_price: "", quoted_at: localDateTime(new Date()),
  source_type: "WEB_PUBLIC" as QuoteSource, source_url: "", source_reference: "", specification: "", terms: "", confirmed: false,
  valid_until: localDateTime(new Date(Date.now() + 24 * 3600000)) })
const realSuppliers = computed(() => suppliers.value.filter(s => s.active && !s.demo_data))
watch(realSuppliers, values => { if (!values.some(s => s.id === quoteForm.supplier_id)) quoteForm.supplier_id = values[0]?.id || "" })

async function load(quiet = false): Promise<void> {
  if (!quiet) loading.value = true
  error.value = ""
  try {
    const [supplierPage, quotePage, inventoryPage] = await Promise.all([
      api.suppliers(),
      api.supplierQuotes(),
      auth.user.value?.permissions && !auth.user.value.permissions.includes("inventory:view") ? Promise.resolve({ items: [] }) : api.inventoryItems(),
    ])
    suppliers.value = supplierPage.items
    quotes.value = quotePage.items
    inventory.value = inventoryPage.items.filter(item => item.active)
    if (!quoteForm.inventory_item_id && inventory.value[0]) quoteForm.inventory_item_id = inventory.value[0].id
  } catch (caught) {
    error.value = caught instanceof ApiError ? caught.message : "无法读取供应商数据"
  } finally {
    loading.value = false
  }
}

async function createSupplier(): Promise<void> {
  if (!supplierForm.name.trim() || saving.value) return
  saving.value = true
  error.value = ""
  try {
    await api.createSupplier({ ...supplierForm })
    supplierForm.name = ""
    success.value = "供应商已登记，主体资质仍需核验。"
    await load()
  } catch (caught) {
    error.value = caught instanceof ApiError ? caught.message : "供应商创建失败"
  } finally {
    saving.value = false
  }
}

async function toggleSupplier(item: Supplier): Promise<void> {
  try {
    await api.updateSupplier(item.id, { active: !item.active })
    await load()
  } catch (caught) {
    error.value = caught instanceof ApiError ? caught.message : "供应商状态更新失败"
  }
}

async function createQuote(): Promise<void> {
  if (!quoteForm.supplier_id || !quoteForm.inventory_item_id || !quoteForm.unit_price || saving.value) return
  saving.value = true
  error.value = ""
  try {
    await api.createSupplierQuote({
      source_type: quoteForm.source_type, source_url: quoteForm.source_url || undefined,
      source_reference: quoteForm.source_reference || undefined, specification: quoteForm.specification,
      terms: quoteForm.terms, confirmed: quoteForm.confirmed, valid_until: new Date(quoteForm.valid_until).toISOString(),
      supplier_id: quoteForm.supplier_id,
      inventory_item_id: quoteForm.inventory_item_id,
      unit_price: quoteForm.unit_price,
      quoted_at: new Date(quoteForm.quoted_at).toISOString(),
    })
    quoteForm.unit_price = ""
    quoteForm.quoted_at = localDateTime(new Date())
    quoteForm.confirmed = false
    success.value = "真实报价及来源凭证已保存，可重新生成采购分析。"
    await load()
  } catch (caught) {
    error.value = caught instanceof ApiError ? caught.message : "报价创建失败"
  } finally {
    saving.value = false
  }
}

onMounted(load)
</script>

<template>
  <div class="business-page">
    <header class="business-header">
      <div>
        <p class="overline">
          SUPPLIERS & QUOTES
        </p><h1>供应商与报价</h1><p>登记真实供应商与有来源的报价；公开市场标价由联网分析检索，交易条件仍需核对。</p>
      </div>
      <span class="mock-indicator"><BadgeDollarSign :size="16" /> 来源与有效期可追溯</span>
    </header>
    <div
      v-if="error"
      class="inline-error"
      role="alert"
    >
      {{ error }}
    </div>
    <div
      v-if="success"
      class="inline-success"
      role="status"
    >
      {{ success }}
    </div>
    <div
      v-if="loading"
      class="business-state"
    >
      正在加载供应商与报价...
    </div>
    <template v-else>
      <SupplierDossierInbox @changed="load(true)" />
      <div class="supplier-layout">
        <section>
          <div class="panel-heading">
            <div>
              <p class="overline">
                SUPPLIERS
              </p><h2>供应商</h2>
            </div><span>{{ suppliers.length }} 家</span>
          </div>
          <form
            v-if="canManage"
            class="inline-create-form"
            @submit.prevent="createSupplier"
          >
            <label><span>供应商名称</span><input
              v-model.trim="supplierForm.name"
              placeholder="供应商工商登记全称或真实销售主体"
              required
            ></label>
            <button
              class="primary-button"
              type="submit"
              :disabled="saving"
            >
              <Plus :size="16" />新增
            </button>
          </form>
          <div class="supplier-list">
            <div
              v-for="item in suppliers"
              :key="item.id"
            >
              <span><strong>{{ item.name }}</strong><small>{{ item.demo_data ? 'DEMO 示例资料' : '真实登记 · 背景资料另行核验' }}</small><small v-if="item.credit_code">信用代码：{{ item.credit_code }}</small><small v-if="item.profile?.contact || item.profile?.phone">{{ item.profile?.contact }} · {{ item.profile?.phone }}</small></span>
              <span :class="['status-badge', item.active ? 'success' : 'muted']">{{ item.active ? "启用" : "停用" }}</span>
              <button
                v-if="canManage"
                class="secondary-button"
                type="button"
                @click="editDossier(item)"
              >
                背景资料
              </button>
              <button
                v-if="canManage"
                class="icon-button bordered"
                type="button"
                :title="item.active ? '停用供应商' : '启用供应商'"
                @click="toggleSupplier(item)"
              >
                <Power :size="16" />
              </button>
            </div>
          </div>
          <form
            v-if="dossierSupplier"
            class="business-form supplier-dossier"
            @submit.prevent="saveDossier"
          >
            <h3>{{ dossierSupplier.name }} · 背景资料</h3>
            <label><span>工商登记资料</span><textarea
              v-model="dossier.registration"
              rows="2"
              maxlength="1000"
            /></label>
            <label><span>经营状态</span><input
              v-model="dossier.operating_status"
              maxlength="100"
              placeholder="按工商凭证填写，如存续、注销、吊销"
            ></label>
            <label><span>资质与认证</span><textarea
              v-model="dossier.qualifications"
              rows="2"
              maxlength="1500"
            /></label>
            <label><span>履约记录</span><textarea
              v-model="dossier.performance"
              rows="2"
              maxlength="1500"
            /></label>
            <label><span>司法与其他风险资料</span><textarea
              v-model="dossier.legal_risks"
              rows="2"
              maxlength="1500"
            /></label>
            <label><span>资料来源 / 凭证编号</span><input
              v-model="dossier.source_reference"
              required
              minlength="2"
              maxlength="500"
              placeholder="文档名称、凭证编号或资料来源地址"
            ></label>
            <label class="report-review-confirmation"><input
              v-model="dossier.manually_verified"
              type="checkbox"
            >我已人工核验以上资料</label>
            <p>经营状态经核验为存续的供应商方可正式入围。</p>
            <div class="header-actions">
              <button
                class="secondary-button"
                type="button"
                @click="dossierSupplier = null"
              >
                取消编辑
              </button><button
                class="primary-button"
                type="submit"
                :disabled="saving"
              >
                保存背景资料
              </button>
            </div>
          </form>
        </section>
        <section v-if="canManage">
          <div class="panel-heading">
            <div>
              <p class="overline">
                NEW QUOTE
              </p><h2>新增报价</h2>
            </div><span class="demo-badge">人民币报价</span>
          </div>
          <form
            class="business-form quote-form"
            @submit.prevent="createQuote"
          >
            <label><span>供应商</span><select
              v-model="quoteForm.supplier_id"
              required
            ><option
              v-for="item in realSuppliers"
              :key="item.id"
              :value="item.id"
            >{{ item.name }}</option></select></label>
            <label><span>库存商品</span><select
              v-model="quoteForm.inventory_item_id"
              required
            ><option
              v-for="item in inventory"
              :key="item.id"
              :value="item.id"
            >{{ item.sku }} · {{ item.model }}</option></select></label>
            <label><span>报价来源</span><select v-model="quoteForm.source_type"><option value="WEB_PUBLIC">公开商品页标价（机器核实 + 人工核对）</option><option value="MANUAL_CONFIRMED">人工确认的供应商报价（需凭证）</option></select></label>
            <label><span>人民币单价（元）</span><input
              v-model="quoteForm.unit_price"
              type="number"
              min="0.01"
              step="0.01"
              required
            ></label>
            <label><span>报价时间</span><input
              v-model="quoteForm.quoted_at"
              type="datetime-local"
              required
            ></label>
            <label class="wide-field"><span>原商品页面 URL</span><input
              v-model="quoteForm.source_url"
              type="url"
              :required="quoteForm.source_type === 'WEB_PUBLIC'"
              maxlength="2000"
              placeholder="https://具体商品页面"
            ></label>
            <label><span>凭证或资料来源</span><input
              v-model="quoteForm.source_reference"
              :required="quoteForm.source_type === 'MANUAL_CONFIRMED'"
              maxlength="500"
              placeholder="供应商报价单编号、来源"
            ></label>
            <label><span>有效期至</span><input
              v-model="quoteForm.valid_until"
              type="datetime-local"
              required
            ></label>
            <label class="wide-field"><span>具体型号与配置</span><textarea
              v-model="quoteForm.specification"
              rows="2"
              required
              maxlength="1000"
            /></label>
            <label class="wide-field"><span>价格适用条件</span><textarea
              v-model="quoteForm.terms"
              rows="2"
              required
              maxlength="1500"
              placeholder="是否含税/运费、最小采购量、促销条件及待确认事项"
            /></label>
            <label class="wide-field report-review-confirmation"><input
              v-model="quoteForm.confirmed"
              type="checkbox"
              required
            >我已核对型号、人民币单价、适用条件与来源凭证</label>
            <p
              v-if="!realSuppliers.length"
              class="wide-field"
            >
              请先登记真实供应商；原有示例供应商不能登记为真实报价。
            </p>
            <div class="form-actions wide-field">
              <button
                class="primary-button"
                type="submit"
                :disabled="saving"
              >
                <Plus :size="16" />{{ saving ? "核实并保存中" : "核实并保存报价" }}
              </button>
            </div>
          </form>
        </section>
      </div>
      <section class="quote-history">
        <div class="panel-heading">
          <div>
            <p class="overline">
              QUOTE HISTORY
            </p><h2>报价记录</h2>
          </div><span>{{ quotes.length }} 条</span>
        </div>
        <div
          v-if="quotes.length === 0"
          class="business-state compact"
        >
          暂无报价。
        </div>
        <div
          v-else
          class="table-scroll"
        >
          <table class="business-table">
            <thead><tr><th>商品</th><th>供应商</th><th>单价</th><th>来源</th><th>报价时间</th></tr></thead><tbody>
              <tr
                v-for="quote in quotes"
                :key="quote.id"
              >
                <td><strong>{{ quote.inventory_item.sku }}</strong><small>{{ quote.inventory_item.model }}</small></td><td>{{ quote.supplier.name }}</td><td><MoneyDisplay :value="quote.unit_price" /></td><td><span class="demo-badge">{{ quoteSourceLabels[quote.source_type] }}</span></td><td>{{ new Date(quote.quoted_at).toLocaleString("zh-CN", { hour12: false }) }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </section>
    </template>
  </div>
</template>
