// What a driver tapped while the phone had no signal. Kept on the phone until the server has it, in the order it
// happened, with the time of each tap. Sending the same tap twice is safe: the server ignores the second.
const key = (userId) => `gl-driver-queue-${userId}`
const runsKey = (userId) => `gl-driver-runs-${userId}`

const read = (k) => {
  try {
    return JSON.parse(localStorage.getItem(k)) || []
  } catch {
    return []
  }
}

export const readQueue = (userId) => read(key(userId))
export const writeQueue = (userId, items) => (items.length ? localStorage.setItem(key(userId), JSON.stringify(items)) : localStorage.removeItem(key(userId)))
export const readRuns = (userId) => read(runsKey(userId))
export const writeRuns = (userId, runs) => localStorage.setItem(runsKey(userId), JSON.stringify(runs))

// Updates the server refused, kept until the driver has read them
const refusedKey = (userId) => `gl-driver-refused-${userId}`
export const readRefused = (userId) => read(refusedKey(userId))
export const writeRefused = (userId, items) => (items.length ? localStorage.setItem(refusedKey(userId), JSON.stringify(items)) : localStorage.removeItem(refusedKey(userId)))

const isDone = (s) => s.delivered || s.failed

// The run as it looks after a tap, before the server has confirmed it
export function applyTap(run, tap) {
  if (run.id !== tap.run_id) return run
  if (tap.keys?.length && !run.stops.some(s => tap.keys.includes(s.key))) return run // another run that got the same number
  if (tap.type === 'start') return run.status === 'PLANNED' ? { ...run, status: 'DISPATCHED', departed_at: tap.at } : run
  const stops = run.stops.map((s, i) => {
    if ((tap.key ? s.key !== tap.key : i !== tap.stop) || isDone(s)) return s
    return tap.type === 'failed'
      ? { ...s, failed: true, reason: tap.reason, failed_at: tap.at }
      : { ...s, delivered: true, delivered_at: tap.at, received_by: tap.received_by, ...(tap.returned && { returned: tap.returned, returned_reason: tap.reason }) }
  })
  return { ...run, stops, status: stops.every(isDone) ? 'COMPLETED' : run.status }
}

export function requestFor(tap) {
  if (tap.type === 'start') return [`/api/runs/${tap.run_id}`, 'PATCH', { status: 'DISPATCHED', at: tap.at, keys: tap.keys }]
  if (tap.type === 'failed') return [`/api/runs/${tap.run_id}/stops/${tap.stop}/failed`, 'POST', { reason: tap.reason, at: tap.at, key: tap.key }]
  return [`/api/runs/${tap.run_id}/stops/${tap.stop}/delivered`, 'POST', {
    received_by: tap.received_by || null, at: tap.at, key: tap.key,
    ...(tap.returned && { returned: Object.fromEntries(tap.returned.map(x => [x.sku_id, x.boxes])), reason: tap.reason }),
  }]
}
