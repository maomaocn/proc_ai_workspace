import { mount } from '@vue/test-utils'
import { expect, it } from 'vitest'
import AccessSources from './AccessSources.vue'

it('retains each group and direct source instead of collapsing their origin', () => {
  const wrapper = mount(AccessSources, { props: { sources: [{ code: 'supplier:view', name: '查看供应商', effective: true, reason: '', sources: [{ kind: 'GROUP_ROLE', group: '研发组', role: '供应商查看', enabled: true }, { kind: 'GROUP_ROLE', group: '采购组', role: '供应商查看', enabled: true }, { kind: 'USER_PERMISSION', enabled: true, grantor_id: 'grantor' }] }] } })
  expect(wrapper.text()).toContain('研发组'); expect(wrapper.text()).toContain('采购组')
  expect(wrapper.text()).toContain('单独授权'); expect(wrapper.findAll('details p')).toHaveLength(3)
})

it('shows why a retained grant currently has no effect', () => {
  const wrapper = mount(AccessSources, { props: { sources: [{ code: 'supplier:manage', name: '核对供应商', effective: false, reason: '来源停用或依赖未满足', sources: [{ kind: 'DIRECT_ROLE', enabled: false, role: '采购员' }] }] } })
  expect(wrapper.get('summary').text()).toContain('依赖未满足')
  expect(wrapper.text()).toContain('已停用')
})
