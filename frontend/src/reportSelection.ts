import type { ProcurementReport } from './api/types'

export function supplierLists(report: ProcurementReport) {
  const review = report.facts.supplier_review
  const ranking = review?.ranking ?? []
  const alternateIds = new Set(review?.alternate_ids)
  return {
    formal: ranking.filter(row => row.shortlisted).slice(0, 3),
    alternates: ranking.filter(row => !row.shortlisted && alternateIds.has(row.id)).slice(0, 3),
  }
}

export function listedQuotes(report: ProcurementReport) {
  const { candidates, supplier_review } = report.facts
  if (supplier_review?.supplier_count) {
    const { formal, alternates } = supplierLists(report)
    const byId = new Map(candidates.map(candidate => [candidate.id, candidate]))
    return [...formal, ...alternates].flatMap(row => {
      const quotes = (row.candidate_ids ?? [])
        .map(id => byId.get(id))
        .filter(quote => quote !== undefined)
      const quote = quotes.find(item => item.eligible) ?? quotes[0]
      return quote ? [quote] : []
    })
  }

  const bySupplier = new Map<string, ProcurementReport['facts']['candidates'][number]>()
  for (const quote of candidates.slice().sort((left, right) => Number(right.eligible) - Number(left.eligible))) {
    if (!bySupplier.has(quote.supplier_id)) bySupplier.set(quote.supplier_id, quote)
  }
  return [...bySupplier.values()].slice(0, 3)
}
