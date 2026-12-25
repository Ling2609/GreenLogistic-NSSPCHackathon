import { num } from './theme'
import { t } from './i18n'

// One line per product, however the planner split them
export function perProduct(lines) {
  const sum = new Map()
  for (const l of lines || []) sum.set(l.sku_id, { ...l, boxes: (sum.get(l.sku_id)?.boxes || 0) + l.boxes })
  return [...sum.values()]
}

// What is typed under a stop: who received it, and boxes sent back. Returns what to send, or `wrong` with the reason.
export function handOver(stop, draft = {}) {
  const lines = perProduct(stop.lines)
  const typed = lines.map(l => ({ sku_id: l.sku_id, name: l.name, of: l.boxes, text: draft.back?.[l.sku_id] ?? '' })).filter(x => x.text !== '' && Number(x.text) !== 0)
  const name = (draft.name || '').trim()
  if (!typed.length) return { name }
  const returned = typed.map(({ sku_id, name: product, text }) => ({ sku_id, name: product, boxes: Number(text) }))
  const over = typed.find(x => Number(x.text) > x.of)
  if (typed.some(x => !Number.isInteger(Number(x.text)) || Number(x.text) < 0)) return { name, wrong: t('Use whole numbers for the boxes that came back.') }
  if (over) return { name, wrong: t('This stop only had {n} boxes of {product}.', { n: num(over.of), product: over.name }) }
  if (returned.reduce((n, x) => n + x.boxes, 0) >= lines.reduce((n, l) => n + l.boxes, 0)) return { name, wrong: t('Every box came back? Then choose Not delivered instead.') }
  if (!draft.why) return { name, wrong: t('Choose why they came back.') }
  return { name, short: { returned, reason: draft.why } }
}
