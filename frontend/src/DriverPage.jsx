import { useState } from 'react'
import { Route as RouteIcon, Navigation, Check, Snowflake, TriangleAlert } from 'lucide-react'
import { apiFetch, jsonBody, useApi, useAutoRefresh } from './api'
import { Page, Card, ErrorBox, Spinner } from './ui'
import { runStatus, num, clock } from './theme'

const reasons = ['Shop was closed', 'Customer refused the boxes', 'Boxes were damaged or spoiled', "Couldn't reach the place", 'Not enough time']
const isDone = (s) => s.delivered || s.failed

function directions(stop) {
  return `https://www.google.com/maps/dir/?api=1&destination=${stop.lat},${stop.lon}&travelmode=driving`
}

function products(stop) {
  return (stop.lines || []).map(l => `${num(l.boxes)} ${l.name || l.sku_id}`).join(', ')
}

// Who took the boxes, or why nobody could. Opens under the stop so one tap on Delivered stays enough on a normal day.
function StopDetails({ id, busy, onDeliver, onFail }) {
  const [name, setName] = useState('')
  const [reason, setReason] = useState('')
  return (
    <details className="stop-details">
      <summary>Add who received it, or report a problem</summary>
      <div className="stop-details-row">
        <div className="field">
          <label htmlFor={`${id}-by`}>Received by</label>
          <input id={`${id}-by`} className="input" maxLength={120} autoComplete="off" value={name} onChange={e => setName(e.target.value)} />
        </div>
        <button type="button" className="btn btn-sm" disabled={busy || !name.trim()} onClick={() => onDeliver(name.trim())}><Check size={15} aria-hidden="true" /> Delivered to them</button>
      </div>
      <div className="stop-details-row">
        <div className="field">
          <label htmlFor={`${id}-why`}>Couldn't deliver</label>
          <select id={`${id}-why`} className="input" value={reason} onChange={e => setReason(e.target.value)}>
            <option value="">Choose a reason</option>
            {reasons.map(r => <option key={r}>{r}</option>)}
          </select>
        </div>
        <button type="button" className="btn btn-sm btn-bad" disabled={busy || !reason} onClick={() => onFail(reason)}><TriangleAlert size={15} aria-hidden="true" /> Not delivered</button>
      </div>
    </details>
  )
}

function RunCard({ run, busy, onStart, onDeliver, onFail }) {
  const done = run.stops.filter(isDone).length
  const next = run.stops.findIndex(s => !isDone(s))
  const rolling = run.status === 'DISPATCHED'
  const toHub = run.leg === 'linehaul'
  const doneWord = (i) => (!toHub ? 'Delivered' : i < run.stops.length - 1 ? 'Picked up' : 'Arrived')
  return (
    <Card className="driver-run">
      <div className="driver-run-head">
        <div>
          <h2>{run.run_code} from {run.origin_name}</h2>
          <p className="small muted">
            Truck {run.truck_id}, {num(run.boxes)} boxes, about {num(run.km)}&nbsp;km and {num(run.hours, 1)}&nbsp;h
          </p>
        </div>
        <div className="driver-run-tags">
          {run.cold && <span className="pill is-cold"><Snowflake size={13} aria-hidden="true" /> Keep cold</span>}
          <span className={`pill ${runStatus[run.status][1]}`}>{runStatus[run.status][0]}</span>
        </div>
      </div>

      {rolling && (
        <div className="driver-progress" role="progressbar" aria-valuemin={0} aria-valuemax={run.stops.length} aria-valuenow={done}
          aria-label={`${done} of ${run.stops.length} stops done`}>
          <div style={{ width: `${(100 * done) / run.stops.length}%` }} />
          <span>{done} of {run.stops.length} stops done</span>
        </div>
      )}

      <ol className="driver-stops">
        {run.stops.map((s, i) => {
          const isNext = rolling && i === next
          const key = `${run.id}:${i}`
          return (
            <li key={i} className={isDone(s) ? 'is-done' : isNext ? 'is-next' : ''}>
              <span className="stop-n" aria-hidden="true">{s.failed ? '!' : s.delivered ? <Check size={14} strokeWidth={3} /> : i + 1}</span>
              <div className="driver-stop-body">
                <strong>{s.name}</strong>
                <span className="small muted">{products(s) || `${num(s.boxes)} boxes`}</span>
                {s.delivered && s.delivered_at && <span className="small muted">{doneWord(i)} at {clock(s.delivered_at)}{s.received_by ? `, received by ${s.received_by}` : ''}</span>}
                {s.failed && <span className="small is-bad-text">Not delivered: {s.reason}</span>}
                {!isDone(s) && s.arrival_h != null && (
                  <span className="small muted">
                    {run.departed_at
                      ? `Expected around ${clock(new Date(new Date(run.departed_at).getTime() + (s.drive_h ?? s.arrival_h) * 3600_000))}`
                      : `About ${num(s.drive_h ?? s.arrival_h, 1)}\u00a0h after leaving`}
                  </span>
                )}
              </div>
              {!isDone(s) && (
                <div className="driver-stop-actions">
                  <a className="btn btn-quiet btn-sm" href={directions(s)} target="_blank" rel="noreferrer">
                    <Navigation size={15} aria-hidden="true" /> Directions
                  </a>
                  {rolling && (
                    <button type="button" className={`btn btn-sm ${isNext ? '' : 'btn-quiet'}`} disabled={busy === key}
                      aria-busy={busy === key} onClick={() => onDeliver(run, i)}>
                      {busy === key ? <Spinner /> : <Check size={15} aria-hidden="true" />} {doneWord(i)}
                    </button>
                  )}
                </div>
              )}
              {isNext && !toHub && <StopDetails id={`s-${run.id}-${i}`} busy={busy === key} onDeliver={name => onDeliver(run, i, name)} onFail={why => onFail(run, i, why)} />}
            </li>
          )
        })}
      </ol>

      {run.status === 'PLANNED' && (
        <div className="form-actions driver-start">
          <button type="button" className="btn" disabled={busy === run.id} aria-busy={busy === run.id} onClick={() => onStart(run)}>
            {busy === run.id && <Spinner />} Start this run
          </button>
        </div>
      )}
    </Card>
  )
}

export default function DriverPage() {
  const runs = useApi('/api/runs/mine')
  const [local, setLocal] = useState({}) // run id -> latest copy from our own changes
  const [busy, setBusy] = useState(null)
  const [error, setError] = useState('')

  // Pick up new runs from the dispatcher without a reload
  useAutoRefresh(runs.refresh)

  const act = async (key, path, init) => {
    setBusy(key)
    setError('')
    try {
      const run = await apiFetch(path, init)
      setLocal(l => ({ ...l, [run.id]: run }))
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(null)
    }
  }
  const start = (r) => act(r.id, `/api/runs/${r.id}`, {
    method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ status: 'DISPATCHED' }),
  })
  const deliver = (r, i, name) => act(`${r.id}:${i}`, `/api/runs/${r.id}/stops/${i}/delivered`, jsonBody('POST', { received_by: name || null }))
  const fail = (r, i, reason) => act(`${r.id}:${i}`, `/api/runs/${r.id}/stops/${i}/failed`, jsonBody('POST', { reason }))

  // Our own latest copy wins unless the server already knows more (the dispatcher may have moved the run on)
  const progress = r => ['PLANNED', 'DISPATCHED', 'COMPLETED'].indexOf(r.status) * 1000 + r.stops.filter(isDone).length
  const list = (runs.data || runs.previous || []).map(r => (local[r.id] && progress(local[r.id]) >= progress(r) ? local[r.id] : r))
  const open = list.filter(r => r.status !== 'COMPLETED').sort((a, b) => (a.status === 'DISPATCHED' ? -1 : 0) - (b.status === 'DISPATCHED' ? -1 : 0))
  const done = list.filter(r => r.status === 'COMPLETED')
  const stopsLeft = open.reduce((n, r) => n + r.stops.filter(s => !isDone(s)).length, 0)
  const first = !runs.data && !runs.previous

  return (
    <Page icon={<RouteIcon size={22} />} title="My runs"
      intro={open.length ? `${open.length} ${open.length === 1 ? 'run' : 'runs'} to drive, ${stopsLeft} ${stopsLeft === 1 ? 'stop' : 'stops'} left.` : 'Runs on your truck, stop by stop, in driving order.'}>
      {runs.error && <ErrorBox message={runs.error} onRetry={runs.reload} />}
      {error && <div role="alert" className="notice is-bad" style={{ marginBottom: 14 }}>{error}</div>}
      {first && runs.loading && <div className="skeleton" style={{ height: 160 }} />}
      {!first && open.length === 0 && (
        <Card><p className="muted" style={{ margin: 0 }}>Nothing to drive right now. New runs show up here once the dispatcher plans them.</p></Card>
      )}
      <div className="run-cards">
        {open.map(r => <RunCard key={r.id} run={r} busy={busy} onStart={start} onDeliver={deliver} onFail={fail} />)}
      </div>
      {done.length > 0 && (
        <details className="driver-done">
          <summary>{done.length} completed {done.length === 1 ? 'run' : 'runs'}</summary>
          <ul>
            {done.map(r => (
              <li key={r.id}>
                <strong>{r.run_code}</strong> from {r.origin_name}, {r.stops.length} stops, {num(r.boxes)} boxes
                {r.stops.at(-1)?.delivered_at && <span className="muted">, finished {clock(r.stops.at(-1).delivered_at)}</span>}
              </li>
            ))}
          </ul>
        </details>
      )}
    </Page>
  )
}
