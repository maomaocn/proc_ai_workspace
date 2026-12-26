import { flushPromises, mount, RouterLinkStub } from '@vue/test-utils'
import { beforeEach, expect, it, vi } from 'vitest'
import { api } from '../api/client'
import { auth } from '../auth/store'
import { extractionFixture } from './supplierDossierFixtures'
import SupplierExtractionPanel from './SupplierExtractionPanel.vue'
vi.mock('../api/client',()=>({ApiError:class extends Error{},api:{supplierExtraction:vi.fn(),supplierReviewers:vi.fn(),grantSupplierReviewer:vi.fn(),revokeSupplierReviewer:vi.fn(),requestSupplierExtraction:vi.fn()}}))
vi.mock('../auth/store',()=>({auth:{user:{value:{id:'owner',roles:['EMPLOYEE']}}}}))
beforeEach(()=>{vi.clearAllMocks();auth.user.value!.roles=['EMPLOYEE'];vi.mocked(api.supplierExtraction).mockResolvedValue(structuredClone(extractionFixture));vi.mocked(api.supplierReviewers).mockResolvedValue([{id:'buyer',username:'procurement',granted:false}])})
it('keeps employee drafts read-only and grants library access only after an explicit scope confirmation',async()=>{
  const confirm=vi.spyOn(window,'confirm').mockReturnValue(false)
  const wrapper=mount(SupplierExtractionPanel,{props:{documentId:'doc-1',collectionId:'collection-1',canManageAccess:true},global:{stubs:{RouterLink:RouterLinkStub}}});await flushPromises()
  expect(wrapper.text()).toContain('待采购员核对')
  expect(wrapper.findComponent(RouterLinkStub).exists()).toBe(false)
  const button=wrapper.findAll('button').find(row=>row.text()==='授权查看本知识库并核对')!
  await button.trigger('click');expect(api.grantSupplierReviewer).not.toHaveBeenCalled()
  expect(confirm).toHaveBeenCalledWith(expect.stringContaining('全部资料'))
  confirm.mockReturnValue(true)
  await button.trigger('click');await flushPromises()
  expect(api.grantSupplierReviewer).toHaveBeenCalledWith('collection-1','buyer')
  wrapper.unmount();confirm.mockRestore()
})
it('shows a direct review entry only to a procurement reviewer',async()=>{
  auth.user.value!.roles=['PROCUREMENT']
  const wrapper=mount(SupplierExtractionPanel,{props:{documentId:'doc-1',collectionId:'collection-1',canManageAccess:false},global:{stubs:{RouterLink:RouterLinkStub}}});await flushPromises()
  expect(wrapper.findComponent(RouterLinkStub).props('to')).toEqual({path:'/suppliers',query:{draft:'draft-1'}})
  expect(api.supplierReviewers).not.toHaveBeenCalled();wrapper.unmount()
})

it('opens the referenced supplier with its own review and quote states, and lets the owner search the document', async () => {
  const draft = extractionFixture.drafts[0]!
  vi.mocked(api.supplierExtraction).mockResolvedValue({
    ...extractionFixture,
    drafts: [
      { ...draft, id: 'other', status: 'CONFIRMED', quote_id: 'quote-1', proposed: { ...draft.proposed, name: 'DEMO001 其他供应商' } },
      { ...draft, id: '008', status: 'PENDING', quote_id: null, proposed: { ...draft.proposed, name: 'DEMO008 云签作办公设备有限公司（虚构）' } },
    ],
  })
  const wrapper = mount(SupplierExtractionPanel, { props: {
    documentId: 'doc-1', collectionId: 'collection-1', canManageAccess: false, supplier: 'DEMO008',
  } })
  await flushPromises()
  expect(wrapper.findAll('.supplier-draft-summary li')).toHaveLength(1)
  expect(wrapper.get('.supplier-draft-summary li').text()).toContain('DEMO008')
  expect(wrapper.get('.supplier-draft-summary li').text()).toContain('待采购员核对')
  expect(wrapper.get('.supplier-draft-summary li').text()).toContain('未登记关联报价')
  const filter = wrapper.get('input[type=search]')
  await filter.setValue('ｄｅｍｏ００１')
  expect(wrapper.get('.supplier-draft-summary li').text()).toContain('已登记关联报价')
  await filter.setValue('DEMO999')
  expect(wrapper.text()).toContain('当前文档没有匹配的供应商档案')
  wrapper.unmount()
})

it('focuses the dossier from the cited chunk when the same extraction finishes loading', async () => {
  vi.useFakeTimers()
  const previous = Object.getOwnPropertyDescriptor(HTMLElement.prototype, 'scrollIntoView')
  const scroll = vi.fn()
  Object.defineProperty(HTMLElement.prototype, 'scrollIntoView', { configurable: true, value: scroll })
  const draft = extractionFixture.drafts[0]!
  const supplier = 'DEMO002 启印格办公设备有限公司（虚构）'
  const makeDraft = (id: string, chunk: string, quote: string | null) => ({
    ...draft, id, status: 'CONFIRMED' as const, supplier_name: supplier, quote_id: quote,
    proposed: { ...draft.proposed, name: `${id}号档案` },
    evidence: [{ ...draft.evidence[0]!, chunk_id: chunk }],
  })
  vi.mocked(api.supplierExtraction)
    .mockResolvedValueOnce({ ...extractionFixture, status: 'RUNNING', drafts: [] })
    .mockResolvedValue({ ...extractionFixture, drafts: [
      makeDraft('第一', 'chunk-1', null), makeDraft('第二', 'chunk-2', 'quote-2'),
    ] })
  const wrapper = mount(SupplierExtractionPanel, { attachTo: document.body, props: {
    documentId: 'doc-1', collectionId: 'collection-1', canManageAccess: false, supplier, supplierChunk: 'chunk-2',
  } })
  try {
    await flushPromises()
    expect(scroll).not.toHaveBeenCalled()
    await vi.advanceTimersByTimeAsync(3000)
    await flushPromises()
    const target = wrapper.get('[data-referenced-supplier]')
    expect(target.text()).toContain('第二号档案')
    expect(target.text()).toContain('已登记关联报价')
    expect(document.activeElement).toBe(target.element)
    expect(scroll.mock.contexts).toEqual([target.element])
    expect(scroll).toHaveBeenCalledWith({ block: 'center' })

    await wrapper.setProps({ supplierChunk: 'chunk-1' })
    const switched = wrapper.get('[data-referenced-supplier]')
    expect(switched.text()).toContain('第一号档案')
    expect(document.activeElement).toBe(switched.element)
  } finally {
    wrapper.unmount()
    if (previous) Object.defineProperty(HTMLElement.prototype, 'scrollIntoView', previous)
    else Reflect.deleteProperty(HTMLElement.prototype, 'scrollIntoView')
    vi.useRealTimers()
  }
})
