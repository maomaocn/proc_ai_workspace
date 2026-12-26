import type { SupplierDossier, SupplierExtraction } from '../api/types'
export const dossierFixture: SupplierDossier = {
  id:'draft-1',extraction_id:'extraction-1',document_id:'doc-1',collection_id:'collection-1',filename:'供应商档案.md',
  source_index_version:1,status:'PENDING',version:0,demo_data:true,supplier_id:null,supplier_name:null,quote_id:null,
  reviewed_profile:null,reviewed_by:null,reviewed_at:null,review_comment:null,created_at:'2026-11-24T00:00:00Z',updated_at:'2026-11-24T00:00:00Z',
  proposed:{name:'TEST设备（虚构）',credit_code:null,contact:'测试联系人',phone:'13800000001',email:'',address:'',categories:['打印机'],notes:'',
    facts:{price:{value:'3000.00',excerpt:'单价3000元',source_id:'knowledge:1'},stock:{value:'20',excerpt:'可供数量20台',source_id:'knowledge:1'}}},
  evidence:[{source_id:'knowledge:1',document_id:'doc-1',chunk_id:'chunk-1',filename:'供应商档案.md',page_number:1,excerpt:'TEST设备（虚构），单价3000元；可供数量20台。'}],
}
export const extractionFixture: SupplierExtraction = {id:'extraction-1',document_id:'doc-1',source_index_version:1,status:'READY',provider:'MOCK',model:'deterministic-extraction',warnings:[],error_code:null,finished_at:'2026-11-24T00:01:00Z',drafts:[dossierFixture]}
