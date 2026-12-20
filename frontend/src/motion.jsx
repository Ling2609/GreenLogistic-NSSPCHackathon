// Motion helpers. Every effect here explains a change (a number moving to its new value, a route
// being driven, a step finishing) and is skipped when the person asks for reduced motion.
import { useEffect, useState } from 'react'
import { CircleMarker } from 'react-leaflet'

const query = typeof window !== 'undefined' && window.matchMedia ? window.matchMedia('(prefers-reduced-motion: reduce)') : null

function useReducedMotion() {
  const [reduced, setReduced] = useState(() => !!query?.matches)
  useEffect(() => {
    if (!query) return undefined
    const on = () => setReduced(query.matches)
    query.addEventListener('change', on)
    return () => query.removeEventListener('change', on)
  }, [])
  return reduced
}

const easeOut = t => 1 - Math.pow(1 - t, 3)

// Split "RM 12,345.60 a week" into prefix, number and suffix so only the number counts.
function parse(text) {
  const m = String(text).match(/^(.*?)(-?\d[\d,]*(?:\.\d+)?)(.*)$/s)
  if (!m) return null
  const [, pre, raw, post] = m
  const decimals = (raw.split('.')[1] || '').length
  return { pre, post, value: Number(raw.replace(/,/g, '')), decimals, grouped: raw.includes(',') || Math.abs(Number(raw.replace(/,/g, ''))) >= 1000 }
}

function format(n, { decimals, grouped }) {
  return n.toLocaleString('en-MY', { minimumFractionDigits: decimals, maximumFractionDigits: decimals, useGrouping: grouped })
}

// A number that counts from its last value to the new one in about half a second.
// Screen readers and tests get the final text straight away; only the visible copy animates.
const at = a => a.from + (a.to - a.from) * easeOut(a.t)

export function CountUp({ value, duration = 650 }) {
  const reduced = useReducedMotion()
  const target = parse(value)
  const end = target ? target.value : null
  const [anim, setAnim] = useState({ from: 0, to: null, t: 0 })

  useEffect(() => {
    if (end === null || reduced) return undefined
    let frame
    const t0 = performance.now()
    const tick = now => {
      const t = Math.min(1, (now - t0) / duration)
      setAnim(a => a.to === end ? { ...a, t } : { from: a.to === null ? 0 : at(a), to: end, t })
      if (t < 1) frame = requestAnimationFrame(tick)
    }
    frame = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(frame)
  }, [end, reduced, duration])

  if (!target || reduced) return value
  const settled = anim.to === end && anim.t >= 1
  const n = anim.to === end ? at(anim) : anim.to === null ? 0 : at(anim)
  return (
    <>
      <span className="count-up" aria-hidden="true">{settled ? value : `${target.pre}${format(n, target)}${target.post}`}</span>
      <span className="sr-only">{value}</span>
    </>
  )
}

function along(path, t) {
  // Position at fraction t of the path's length (straight-line segments in lat/lon space)
  const seg = []
  let total = 0
  for (let i = 1; i < path.length; i++) {
    const d = Math.hypot(path[i][0] - path[i - 1][0], path[i][1] - path[i - 1][1])
    seg.push(d); total += d
  }
  let left = t * total
  for (let i = 0; i < seg.length; i++) {
    if (left <= seg[i] || i === seg.length - 1) {
      const f = seg[i] ? Math.min(1, left / seg[i]) : 1
      return [path[i][0] + (path[i + 1][0] - path[i][0]) * f, path[i][1] + (path[i + 1][1] - path[i][1]) * f]
    }
    left -= seg[i]
  }
  return path[path.length - 1]
}

// A truck that drives a selected route once, so the order of stops is easy to follow, then leaves
// the map as it was. With reduced motion there is no truck; the highlighted route says it all.
export function DrivingTruck({ path, color, seconds = 3 }) {
  const reduced = useReducedMotion()
  const [t, setT] = useState(0)

  useEffect(() => {
    if (!path || path.length < 2 || reduced) return undefined
    let frame
    const t0 = performance.now()
    const tick = now => {
      const k = Math.min(1, (now - t0) / (seconds * 1000))
      setT(k)
      if (k < 1) frame = requestAnimationFrame(tick)
    }
    frame = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(frame)
  }, [path, reduced, seconds])

  if (!path || path.length < 2 || reduced || t >= 1) return null
  const pos = along(path, t < 0.5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2)
  return (
    <CircleMarker center={pos} radius={8} interactive={false}
      pathOptions={{ className: 'truck-dot', color: '#fff', weight: 3, fillColor: color, fillOpacity: 1 }} />
  )
}
