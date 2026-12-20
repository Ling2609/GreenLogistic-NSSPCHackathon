// Small SVG charts with no extra dependency. Thin marks, recessive grid, legend plus
// direct end labels, hover tooltips, and a table view for every chart.
import { useEffect, useRef, useState } from 'react'

function useWidth() {
  const ref = useRef(null)
  const [width, setWidth] = useState(0)
  useEffect(() => {
    if (!ref.current) return undefined
    const ro = new ResizeObserver(([e]) => setWidth(Math.floor(e.contentRect.width)))
    ro.observe(ref.current)
    return () => ro.disconnect()
  }, [])
  return [ref, width]
}

// Clean tick values from 0 to a little above the max
function ticks(max, count = 4) {
  if (max <= 0) return [0, 1]
  const raw = max / count
  const mag = 10 ** Math.floor(Math.log10(raw))
  const step = [1, 2, 2.5, 5, 10].map(m => m * mag).find(s => s >= raw)
  const out = []
  for (let v = 0; v <= max + step * 0.001; v += step) out.push(v)
  if (out[out.length - 1] < max) out.push(out[out.length - 1] + step)
  return out
}

const compact = (v) => (Math.abs(v) >= 10000 ? `${Math.round(v / 1000)}K` : Math.round(v).toLocaleString('en-MY'))

function Legend({ series }) {
  return (
    <div className="chart-legend">
      {series.map(s => <span key={s.id}><i style={{ background: s.color }} />{s.label}</span>)}
    </div>
  )
}

function TableView({ caption, columns, rows }) {
  return (
    <details className="chart-table">
      <summary>Show as a table</summary>
      <div className="table-wrap">
        <table className="table">
          <caption className="sr-only">{caption}</caption>
          <thead><tr>{columns.map((c, i) => <th key={c} className={i ? 'num' : ''}>{c}</th>)}</tr></thead>
          <tbody>{rows.map((r, i) => <tr key={i}>{r.map((v, j) => <td key={j} className={j ? 'num' : ''}>{v}</td>)}</tr>)}</tbody>
        </table>
      </div>
    </details>
  )
}

const PAD = { top: 14, right: 64, bottom: 34, left: 52 }

export function LineChart({ title, series, xValues, xFmt = String, yFmt = compact, tipFmt = yFmt, xTitle, height = 260 }) {
  const [ref, width] = useWidth()
  const [hover, setHover] = useState(null)
  const w = Math.max(width, 280)
  const iw = w - PAD.left - PAD.right
  const ih = height - PAD.top - PAD.bottom
  const yMax = Math.max(...series.flatMap(s => s.values), 0)
  const yt = ticks(yMax)
  const top = yt[yt.length - 1]
  const x = (i) => PAD.left + (xValues.length === 1 ? iw / 2 : (i / (xValues.length - 1)) * iw)
  const y = (v) => PAD.top + ih - (v / top) * ih

  const onMove = (e) => {
    const box = e.currentTarget.getBoundingClientRect()
    const px = ((e.clientX - box.left) / box.width) * w
    const i = Math.round(((px - PAD.left) / iw) * (xValues.length - 1))
    setHover(Math.max(0, Math.min(xValues.length - 1, i)))
  }

  // Keep end labels apart when lines finish close together
  const ends = series.map(s => ({ id: s.id, label: s.label, y: y(s.values[s.values.length - 1]) })).sort((a, b) => a.y - b.y)
  for (let i = 1; i < ends.length; i++) if (ends[i].y - ends[i - 1].y < 14) ends[i].y = ends[i - 1].y + 14

  return (
    <figure className="chart">
      <figcaption className="chart-title">{title}</figcaption>
      <Legend series={series} />
      <div ref={ref} className="chart-plot" style={{ height }}>
        {width > 0 && (
          <svg width={w} height={height} role="img" aria-label={title} onMouseMove={onMove} onMouseLeave={() => setHover(null)}>
            {yt.map(t => (
              <g key={t}>
                <line x1={PAD.left} x2={PAD.left + iw} y1={y(t)} y2={y(t)} className="chart-grid" />
                <text x={PAD.left - 8} y={y(t)} className="chart-tick" textAnchor="end" dominantBaseline="middle">{yFmt(t)}</text>
              </g>
            ))}
            {xValues.map((v, i) => (
              <text key={v} x={x(i)} y={PAD.top + ih + 18} className="chart-tick" textAnchor="middle">{xFmt(v)}</text>
            ))}
            {xTitle && <text x={PAD.left + iw / 2} y={height - 2} className="chart-tick" textAnchor="middle">{xTitle}</text>}
            {hover !== null && <line x1={x(hover)} x2={x(hover)} y1={PAD.top} y2={PAD.top + ih} className="chart-crosshair" />}
            {series.map(s => (
              <g key={s.id}>
                <polyline className={s.dash ? 'chart-line-fade' : 'chart-line-draw'} pathLength={s.dash ? undefined : 1} fill="none" stroke={s.color} strokeWidth="2" strokeLinejoin="round" strokeLinecap="round" strokeDasharray={s.dash}
                  points={s.values.map((v, i) => `${x(i)},${y(v)}`).join(' ')} />
                {s.values.map((v, i) => (
                  <circle key={i} className="chart-dot" style={{ '--i': i }} cx={x(i)} cy={y(v)} r={hover === i ? 5 : 3.5} fill={s.color} stroke="var(--surface)" strokeWidth="2" />
                ))}
              </g>
            ))}
            {ends.map(e => (
              <text key={e.id} x={PAD.left + iw + 8} y={e.y} className="chart-end" dominantBaseline="middle">{e.label}</text>
            ))}
          </svg>
        )}
        {hover !== null && width > 0 && (
          <div className="chart-tip" style={{ left: Math.min(x(hover) + 12, w - 190), top: 8 }}>
            <strong>{xTitle ? `${xTitle}: ` : ''}{xFmt(xValues[hover])}</strong>
            {[...series].sort((a, b) => a.values[hover] - b.values[hover]).map(s => (
              <div key={s.id}><i style={{ background: s.color }} />{s.label}<b>{tipFmt(s.values[hover])}</b></div>
            ))}
          </div>
        )}
      </div>
      <TableView caption={title} columns={[xTitle || '', ...series.map(s => s.label)]}
        rows={xValues.map((v, i) => [xFmt(v), ...series.map(s => tipFmt(s.values[i]))])} />
    </figure>
  )
}

export function GroupedBarChart({ title, series, groups, yFmt = compact, tipFmt = yFmt, height = 260, onSelect, selected }) {
  const [ref, width] = useWidth()
  const [hover, setHover] = useState(null)
  const w = Math.max(width, 280)
  const pad = { ...PAD, right: 12 }
  const iw = w - pad.left - pad.right
  const ih = height - pad.top - pad.bottom
  const yMax = Math.max(...groups.flatMap(g => series.map(s => g.values[s.id] || 0)), 0)
  const yt = ticks(yMax)
  const top = yt[yt.length - 1]
  const band = iw / groups.length
  const bar = Math.min(24, (band * 0.7) / series.length - 2)
  const y = (v) => pad.top + ih - (v / top) * ih

  return (
    <figure className="chart">
      <figcaption className="chart-title">{title}</figcaption>
      <Legend series={series} />
      <div ref={ref} className="chart-plot" style={{ height }}>
        {width > 0 && (
          <svg width={w} height={height} role="img" aria-label={title} onMouseLeave={() => setHover(null)}>
            {yt.map(t => (
              <g key={t}>
                <line x1={pad.left} x2={pad.left + iw} y1={y(t)} y2={y(t)} className="chart-grid" />
                <text x={pad.left - 8} y={y(t)} className="chart-tick" textAnchor="end" dominantBaseline="middle">{yFmt(t)}</text>
              </g>
            ))}
            {groups.map((g, gi) => {
              const gx = pad.left + gi * band + (band - series.length * (bar + 2)) / 2
              return (
                <g key={g.id} onMouseEnter={() => setHover(gi)} onClick={() => onSelect?.(g.id)} style={{ cursor: onSelect ? 'pointer' : 'default' }}>
                  <rect x={pad.left + gi * band} y={pad.top} width={band} height={ih + 24} fill={hover === gi || selected === g.id ? 'var(--surface-sunk)' : 'transparent'} />
                  {series.map((s, si) => {
                    const v = g.values[s.id] || 0
                    const h = Math.max(0, pad.top + ih - y(v))
                    const bx = gx + si * (bar + 2)
                    const r = Math.min(4, h, bar / 2)
                    return (
                      <path key={s.id} fill={s.color} className="chart-bar" style={{ '--i': gi, transformOrigin: `0 ${pad.top + ih}px` }}
                        d={`M${bx},${pad.top + ih} V${pad.top + ih - h + r} Q${bx},${pad.top + ih - h} ${bx + r},${pad.top + ih - h} H${bx + bar - r} Q${bx + bar},${pad.top + ih - h} ${bx + bar},${pad.top + ih - h + r} V${pad.top + ih} Z`} />
                    )
                  })}
                  <text x={pad.left + gi * band + band / 2} y={pad.top + ih + 18} className="chart-tick" textAnchor="middle"
                    fontWeight={selected === g.id ? 700 : 400}>{g.label}</text>
                </g>
              )
            })}
            <line x1={pad.left} x2={pad.left + iw} y1={pad.top + ih} y2={pad.top + ih} className="chart-axis" />
          </svg>
        )}
        {hover !== null && width > 0 && (
          <div className="chart-tip" style={{ left: Math.min(pad.left + hover * band + band / 2 + 8, w - 200), top: 8 }}>
            <strong>{groups[hover].title || groups[hover].label}</strong>
            {series.map(s => (
              <div key={s.id}><i style={{ background: s.color }} />{s.label}<b>{tipFmt(groups[hover].values[s.id] || 0)}</b></div>
            ))}
          </div>
        )}
      </div>
      <TableView caption={title} columns={['', ...series.map(s => s.label)]}
        rows={groups.map(g => [g.title || g.label, ...series.map(s => tipFmt(g.values[s.id] || 0))])} />
    </figure>
  )
}
