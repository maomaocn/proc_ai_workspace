<script setup lang="ts">
import { computed } from "vue"
import type { ProcurementReport } from "../api/types"
import { listedQuotes } from "../reportSelection"

const props = defineProps<{ report: ProcurementReport; ids: string[] }>()
const quotes = computed(() => new Map(
  (props.report.facts.approval_basis === "KNOWLEDGE" ? [] : listedQuotes(props.report))
    .map(row => [row.source, row]),
))
const entries = computed(() => props.ids.map(id => {
  const source = props.report.facts.sources[id]
  const quote = quotes.value.get(id)
  const title = source?.kind === "CONFIRMED_REQUIREMENT" ? "已确认需求"
    : quote ? `${quote.supplier} · 登记报价`
      : [source?.supplier_name, source?.filename || source?.reference || id].filter(Boolean).join(' · ')
  return { id, source, quote, title }
}))
function publicLink(value?: string) {
  try {
    const url = new URL(value || '')
    return ['http:', 'https:'].includes(url.protocol) && !url.username && !url.password ? url.href : undefined
  } catch { return undefined }
}
</script>

<template>
  <ul class="report-evidence-list">
    <li
      v-for="entry in entries"
      :key="entry.id"
    >
      <a
        v-if="entry.quote"
        :href="`#report-quote-${entry.quote.id}`"
      >{{ entry.title }}</a>
      <a
        v-else-if="entry.source?.kind === 'CONFIRMED_REQUIREMENT' && Object.keys(report.facts.requirement).length"
        href="#report-requirements"
      >{{ entry.title }}</a>
      <RouterLink
        v-else-if="entry.source?.document_id"
        :to="{
          name: 'knowledge-document',
          params: { documentId: entry.source.document_id },
          query: {
            chunk: entry.source.chunk_id,
            ...(entry.source.page_number ? { page: String(entry.source.page_number) } : {}),
            ...(entry.source.excerpt_start != null && entry.source.excerpt_end != null
              ? { excerptStart: String(entry.source.excerpt_start), excerptEnd: String(entry.source.excerpt_end) }
              : {}),
          },
        }"
      >
        {{ entry.title }}{{ entry.source.page_number ? ` · 第 ${entry.source.page_number} 页` : '' }}
        {{ entry.source.page_review_id ? ' · 人工校准' : '' }}
      </RouterLink>
      <a
        v-else-if="publicLink(entry.source?.url)"
        :href="publicLink(entry.source?.url)"
        target="_blank"
        rel="noopener noreferrer"
      >{{ entry.title }}</a>
      <span v-else>{{ entry.title }}</span>
      <small v-if="entry.source?.excerpt && ['LOCAL_SUPPLIER_DOSSIER', 'SUPPLIER_BACKGROUND_FIXTURE', 'PROCUREMENT_CHECK', 'DEMO_QUOTE', 'MANUAL_CONFIRMED', 'WEB_PUBLIC'].includes(entry.source.kind)">
        {{ entry.source.excerpt }}
      </small>
    </li>
  </ul>
</template>
