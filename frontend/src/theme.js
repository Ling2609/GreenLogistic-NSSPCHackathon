import { locale, t } from './i18n'

// Colours the map needs as values (CSS can't reach Leaflet's SVG options), and number formats.
export const optionColors = { A: '#b4483c', B: '#2e6fa7', C: '#c08a1a' }
export const optionNames = { A: 'Direct', B: 'Milk runs', C: 'Hubs' }
export const optionHints = { A: 'Each farm drives straight to each customer', B: 'One truck visits several customers in a loop', C: 'Boxes are gathered at a shared hub first' }
export const mapColors = { farm: '#2f6b4f', customer: '#2e6fa7', late: '#b03a2e', hub: '#c08a1a' }

export const rm = (n) => `RM ${Number(n || 0).toLocaleString('en-MY', { maximumFractionDigits: 0 })}`
export const money = (n) => `RM ${Number(n || 0).toLocaleString('en-MY', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
export const num = (n, digits = 0) => Number(n || 0).toLocaleString('en-MY', { maximumFractionDigits: digits })

// Order and run statuses: words people read, and the pill style for each
export const orderStatus = {
  PENDING: ['Waiting to confirm', 'is-amb'],
  CONFIRMED: ['Confirmed', 'is-cold'],
  PLANNED: ['On a truck plan', 'is-hub'],
  DISPATCHED: ['On the road', 'is-hub'],
  DELIVERED: ['Delivered', 'is-ok'],
  CANCELLED: ['Cancelled', 'is-bad'],
  UNSERVED: ['No supply', 'is-bad'],
  FAILED: ['Not delivered', 'is-bad'],
}
// Times are shown in the reader's own time zone
export const dayTime = (iso) => new Date(iso).toLocaleString(locale(), { weekday: 'short', day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit' })
export const clock = (iso) => new Date(iso).toLocaleTimeString(locale(), { hour: 'numeric', minute: '2-digit' })

// The day in Malaysia, as 2026-12-24: delivery days are Malaysian days wherever the reader is
export const today = () => new Date().toLocaleDateString('en-CA', { timeZone: 'Asia/Kuala_Lumpur' })
// "today", "tomorrow" or "Fri 25 Dec" for a day like 2026-12-25
export function dayName(day) {
  const ahead = Math.round((new Date(`${day}T00:00:00Z`) - new Date(`${today()}T00:00:00Z`)) / 86_400_000)
  if (ahead === 0) return t('today')
  if (ahead === 1) return t('tomorrow')
  return new Date(`${day}T00:00:00Z`).toLocaleDateString(locale(), { weekday: 'short', day: 'numeric', month: 'short', timeZone: 'UTC' })
}

export const runStatus = {
  PLANNED: ['Planned', 'is-amb'],
  DISPATCHED: ['On the road', 'is-hub'],
  COMPLETED: ['Completed', 'is-ok'],
}
export const truckStatus = { AVAILABLE: ['Available', 'is-ok'], MAINTENANCE: ['In maintenance', 'is-bad'], OFF_DUTY: ['Off duty', 'is-amb'] }
