import { flushPromises, mount, RouterLinkStub, type VueWrapper } from '@vue/test-utils'
import { beforeEach, expect, it, vi } from 'vitest'
import { api, ApiError } from '../api/client'
import SupplierDossierReview from './SupplierDossierReview.vue'
import { dossierFixture } from './supplierDossierFixtures'
vi.mock('../api/client',()=>({ApiError:class extends Error{constructor(message:string,public status:number,public code:string){super(message)}},api:{suppliers:vi.fn(),inventoryItems:vi.fn(),confirmSupplierDossier:vi.fn(),rejectSupplierDossier:vi.fn()}}))
function input(wrapper:VueWrapper,text:string,selector='input'){return wrapper.findAll('label').find(label=>label.text().includes(text))!.get(selector)}
beforeEach(()=>{vi.clearAllMocks();vi.mocked(api.suppliers).mockResolvedValue({items:[],total:0,page:1,page_size:100});vi.mocked(api.inventoryItems).mockResolvedValue({items:[{id:'item-1',sku:'TEST-1',model:'TEST打印机',category:'打印机',available_qty:20,reference_price:'3000.00',active:true,created_at:'',updated_at:''}],total:1,page:1,page_size:100})})
function render(){return mount(SupplierDossierReview,{props:{draft:structuredClone(dossierFixture)},global:{stubs:{teleport:true,RouterLink:RouterLinkStub}}})}
it('requires identity review, keeps TEST classification and prevents duplicate confirmations while saving',async()=>{
  const wrapper=render();await flushPromises()
  const button=wrapper.findAll('button').find(row=>row.text()==='确认并关联供应商')!
  expect(button.attributes('disabled')).toBeDefined()
  expect(input(wrapper,'测试供应商').attributes('disabled')).toBeDefined()
  await input(wrapper,'核对依据','textarea').setValue('已核对原文主体')
  await input(wrapper,'我已核对供应商主体').setValue(true)
  let resolve!: (value:typeof dossierFixture)=>void
  vi.mocked(api.confirmSupplierDossier).mockImplementation(()=>new Promise(r=>{resolve=r}))
  await wrapper.get('form').trigger('submit');await wrapper.get('form').trigger('submit')
  expect(api.confirmSupplierDossier).toHaveBeenCalledTimes(1)
  const body=vi.mocked(api.confirmSupplierDossier).mock.calls[0][1]
  expect(body.demo_data).toBe(true);expect(body.quote).toBeNull();expect(body.profile).not.toHaveProperty('facts')
  resolve({...dossierFixture,status:'CONFIRMED',version:1,supplier_id:'supplier-1'});await flushPromises()
  expect(wrapper.emitted('complete')).toHaveLength(1);wrapper.unmount()
})
it('submits an explicitly reviewed CNY quote and redacts the form if source permission is lost',async()=>{
  const wrapper=render();await flushPromises()
  await input(wrapper,'核对依据','textarea').setValue('已核对文件及规格')
  await input(wrapper,'我已核对供应商主体').setValue(true)
  await input(wrapper,'同时核对并登记').setValue(true)
  await input(wrapper,'对应库存商品','select').setValue('item-1')
  await input(wrapper,'税运、交期','textarea').setValue('TEST含税含运，七日交付')
  await input(wrapper,'已核对人民币币种').setValue(true)
  vi.mocked(api.confirmSupplierDossier).mockRejectedValue(new ApiError('来源授权已失效',403,'FORBIDDEN'))
  await wrapper.get('form').trigger('submit');await flushPromises()
  expect(vi.mocked(api.confirmSupplierDossier).mock.calls[0][1].quote).toMatchObject({inventory_item_id:'item-1',unit_price:'3000.00',currency:'CNY',confirmed:true,valid_until:null,specification:'TEST打印机'})
  expect(wrapper.get('[role="alert"]').text()).toContain('来源授权已失效')
  expect(wrapper.find('form').exists()).toBe(false);wrapper.unmount()
})
