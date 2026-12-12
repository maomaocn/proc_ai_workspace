/** The route guard and permission-refresh handler must use identical page requirements. */
export function routePermissions(name: unknown, permission: unknown, configured: Record<string, string[]>): string[] {
  const component = ({ 'knowledge-document': 'knowledge', 'procurement-new': 'procurements', 'procurement-detail': 'procurements', 'approval-detail': 'approvals', 'workflow-run-detail': 'workflow-runs', 'agent-run-detail': 'agent-runs' } as Record<string, string>)[String(name)] || String(name)
  const required = [...(configured[component] || []), ...(permission ? [String(permission)] : [])]
  const fixed: Record<string, string> = { knowledge: 'knowledge:use', procurements: 'procurement:use', inventory: 'inventory:view' }
  if (fixed[component]) required.push(fixed[component])
  return required
}
