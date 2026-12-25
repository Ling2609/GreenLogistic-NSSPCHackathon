import { useCallback, useEffect, useState } from 'react'
import { Route as RouteIcon, Navigation, Check, Snowflake, TriangleAlert, CloudOff, Download } from 'lucide-react'
import { apiFetch, jsonBody, useApi, useAutoRefresh } from './api'
import { Page, Card, ErrorBox, Notice } from './ui'
import { runStatus, num, clock, dayName, today } from './theme'
import { useAuth } from './auth'
import { t } from './i18n'
import { applyTap, readQueue, readRuns, requestFor, writeQueue, writeRuns } from './driverQueue'

const reasons = ['Shop was closed', 'Customer refused the boxes', 'Boxes were damaged or spoiled', "Couldn't reach the place", 'Not enough time']
const isDone = (s) => s.delivered || s.failed

function directions(stop) {
  return `https://www.google.com/maps/dir/?api=1&destination=${stop.lat},${stop.lon}&travelmode=driving`
}

function products(stop) {
  return (stop.lines || []).map(l => `${num(l.boxes)} ${l.name || l.sku_id}`).join(', ')
}

// Who took the boxes, or why nobody could. Opens under the stop so one tap on Delivered stays enough on a normal day.
function StopDetails({ id, onDeliver, onFail }) {
  const [name, setName] = useState('')
  const [reason, setReason] = useState('')
  return (
    <details className="stop-details">
      <summary>{t('Add who received it, or report a problem')}</summary>
      <div className="stop-details-row">
        <div className="field">
          <label htmlFor={`${id}-by`}>{t('Received by')}</label>
          <input id={`${id}-by`} className="input" maxLength={120} autoComplete="off" value={name} onChange={e => setName(e.target.value)} />
        </div>
        <button type="button" className="btn btn-sm" disabled={!name.trim()} onClick={() => onDeliver(name.trim())}><Check size={15} aria-hidden="true" /> {t('Delivered to them')}</button>
      </div>
      <div className="stop-details-row">
        <div className="field">
          <label htmlFor={`${id}-why`}>{t("Couldn't deliver")}</label>
          <select id={`${id}-why`} className="input" value={reason} onChange={e => setReason(e.target.value)}>
            <option value="">{t('Choose a reason')}</option>
            {reasons.map(r => <option key={r} value={r}>{t(r)}</option>)}
          </select>
        </div>
        <button type="button" className="btn btn-sm btn-bad" disabled={!reason} onClick={() => onFail(reason)}><TriangleAlert size={15} aria-hidden="true" /> {t('Not delivered')}</button>
      </div>
    </details>
  )
}

function RunCard({ run, onStart, onDeliver, onFail }) {
  const done = run.stops.filter(isDone).length
  const next = run.stops.findIndex(s => !isDone(s))
  const rolling = run.status === 'DISPATCHED'
  const toHub = run.leg === 'linehaul'
  const doneWord = (i) => t(!toHub ? 'Delivered' : i < run.stops.length - 1 ? 'Picked up' : 'Arrived')
  return (
    <Card className="driver-run">
      <div className="driver-run-head">
        <div>
          <h2>{t('{run} from {place}', { run: run.run_code, place: run.origin_name })}</h2>
          <p className="small muted">
            {t('Truck {truck}, {boxes} boxes, about {km} km and {hours} h', { truck: run.truck_id, boxes: num(run.boxes), km: num(run.km), hours: num(run.hours, 1) })}
          </p>
          {run.status === 'PLANNED' && run.for_day > today() && <p className="small"><strong>{t('Leaves {day}', { day: dayName(run.for_day) })}</strong></p>}
        </div>
        <div className="driver-run-tags">
          {run.cold && <span className="pill is-cold"><Snowflake size={13} aria-hidden="true" /> {t('Keep cold')}</span>}
          <span className={`pill ${runStatus[run.status][1]}`}>{t(runStatus[run.status][0])}</span>
        </div>
      </div>

      {rolling && (
        <div className="driver-progress" role="progressbar" aria-valuemin={0} aria-valuemax={run.stops.length} aria-valuenow={done}
          aria-label={t('{done} of {all} stops done', { done, all: run.stops.length })}>
          <div style={{ width: `${(100 * done) / run.stops.length}%` }} />
          <span>{t('{done} of {all} stops done', { done, all: run.stops.length })}</span>
        </div>
      )}

      <ol className="driver-stops">
        {run.stops.map((s, i) => {
          const isNext = rolling && i === next
          return (
            <li key={i} className={isDone(s) ? 'is-done' : isNext ? 'is-next' : ''}>
              <span className="stop-n" aria-hidden="true">{s.failed ? '!' : s.delivered ? <Check size={14} strokeWidth={3} /> : i + 1}</span>
              <div className="driver-stop-body">
                <strong>{s.name}</strong>
                <span className="small muted">{products(s) || t('{n} boxes', { n: num(s.boxes) })}</span>
                {s.delivered && s.delivered_at && <span className="small muted">{t(s.received_by ? '{done} at {time}, received by {name}' : '{done} at {time}', { done: doneWord(i), time: clock(s.delivered_at), name: s.received_by })}</span>}
                {s.failed && <span className="small is-bad-text">{t('Not delivered: {reason}', { reason: t(s.reason) })}</span>}
                {!isDone(s) && s.arrival_h != null && (
                  <span className="small muted">
                    {run.departed_at
                      ? t('Expected around {time}', { time: clock(new Date(new Date(run.departed_at).getTime() + (s.drive_h ?? s.arrival_h) * 3600_000)) })
                      : t('About {hours} h after leaving', { hours: num(s.drive_h ?? s.arrival_h, 1) })}
                  </span>
                )}
              </div>
              {!isDone(s) && (
                <div className="driver-stop-actions">
                  <a className="btn btn-quiet btn-sm" href={directions(s)} target="_blank" rel="noreferrer">
                    <Navigation size={15} aria-hidden="true" /> {t('Directions')}
                  </a>
                  {rolling && (
                    <button type="button" className={`btn btn-sm ${isNext ? '' : 'btn-quiet'}`} onClick={() => onDeliver(run, i)}>
                      <Check size={15} aria-hidden="true" /> {doneWord(i)}
                    </button>
                  )}
                </div>
              )}
              {isNext && !toHub && <StopDetails id={`s-${run.id}-${i}`} onDeliver={name => onDeliver(run, i, name)} onFail={why => onFail(run, i, why)} />}
            </li>
          )
        })}
      </ol>

      {run.status === 'PLANNED' && (
        <div className="form-actions driver-start">
          <button type="button" className="btn" onClick={() => onStart(run)}>
            {t('Start this run')}
          </button>
        </div>
      )}
    </Card>
  )
}

// Taps go to the server one at a time, in order. One sender at a time, however many events ask for it.
let sending = null

// Chrome offers to install the app; show that as a button
function InstallButton() {
  const [offer, setOffer] = useState(null)
  useEffect(() => {
    const keep = (e) => { e.preventDefault(); setOffer(e) }
    window.addEventListener('beforeinstallprompt', keep)
    return () => window.removeEventListener('beforeinstallprompt', keep)
  }, [])
  if (!offer) return null
  return (
    <button type="button" className="btn btn-quiet btn-sm driver-install" onClick={() => { offer.prompt(); setOffer(null) }}>
      <Download size={15} aria-hidden="true" /> {t('Put this app on my phone')}
    </button>
  )
}

export default function DriverPage() {
  const { user } = useAuth()
  const runs = useApi('/api/runs/mine')
  const [saved] = useState(() => readRuns(user.id)) // last known runs, for opening without signal
  const [local, setLocal] = useState({}) // run id -> latest copy the server sent back
  const [queue, setQueue] = useState(() => readQueue(user.id))
  const [offline, setOffline] = useState(false)
  const [error, setError] = useState('')
  const [status, setStatus] = useState(null) // what the last tap did
  const { refresh } = runs

  const flush = useCallback(() => {
    if (sending) return sending
    const send = async () => {
      let sent = false
      for (let tap = readQueue(user.id)[0]; tap; tap = readQueue(user.id)[0]) {
        const drop = (bad) => { writeQueue(user.id, readQueue(user.id).filter(t => !bad(t))); setQueue(readQueue(user.id)) }
        const [path, method, body] = requestFor(tap)
        try {
          const run = await apiFetch(path, jsonBody(method, body))
          setLocal(l => ({ ...l, [run.id]: run }))
          setOffline(false)
          drop(t => t.id === tap.id)
          sent = true
        } catch (err) {
          if (err.offline || err.status === 401 || err.status === 429 || err.status >= 500) { // keep it and try again later
            setOffline(true)
            return
          }
          // The server said no. Without its start, a run's later taps can't be accepted either.
          const lost = readQueue(user.id).filter(t => t.run_id === tap.run_id).length - 1
          drop(t => (tap.type === 'start' ? t.run_id === tap.run_id : t.id === tap.id))
          setError(`${tap.name}: ${err.message}${tap.type === 'start' && lost > 0 ? ` ${t("{n} later {n:update for this run wasn't|updates for this run weren't} saved either. Tell the dispatcher what you delivered.", { n: lost })}` : ''}`)
          sent = true
        }
      }
      if (sent) refresh()
    }
    sending = send().finally(() => { sending = null })
    return sending
  }, [user.id, refresh])

  // Send at once when the app opens and when the signal returns. Phones often say "online" a moment before anything
  // gets through, so keep trying every few seconds while something waits or the runs didn't load.
  const waiting = queue.length > 0
  const retry = waiting || Boolean(runs.error)
  useEffect(() => {
    const again = () => { flush(); refresh() }
    flush()
    window.addEventListener('online', again)
    return () => window.removeEventListener('online', again)
  }, [flush, refresh])
  useEffect(() => {
    if (!retry) return undefined
    const again = () => { flush(); refresh() }
    const id = setInterval(again, 8_000)
    document.addEventListener('visibilitychange', again)
    return () => { clearInterval(id); document.removeEventListener('visibilitychange', again) }
  }, [retry, flush, refresh])

  // Pick up new runs from the dispatcher without a reload
  useAutoRefresh(runs.refresh)
  useEffect(() => { if (runs.data) writeRuns(user.id, runs.data) }, [runs.data, user.id])

  const tap = (r, type, more = {}) => {
    setError('')
    const id = `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`
    writeQueue(user.id, [...readQueue(user.id), { id, run_id: r.id, type, at: new Date().toISOString(), name: r.run_code, ...more }])
    setQueue(readQueue(user.id))
    // A tap made while an earlier one is being sent goes right after it
    Promise.resolve(flush()).then(() => { if (readQueue(user.id).some(t => t.id === id)) flush() })
  }
  const start = (r) => { setStatus(null); tap(r, 'start') }
  // A finished run leaves the list, so say what became of it and what comes next
  const report = (r, i, outcome) => {
    const stops = r.stops.map((s, k) => (k === i ? { ...s, ...outcome } : s))
    if (!stops.every(isDone)) {
      setStatus(outcome.failed ? { ok: true, text: t("Saved: {place} wasn't delivered. The dispatcher can see why.", { place: r.stops[i].name }) } : null)
      return
    }
    const failed = stops.filter(s => s.failed).length
    const next = open.find(x => x.id !== r.id)
    const how = failed ? t("{done} of {all} stops delivered, and the dispatcher can see why {left:the other wasn't|the others weren't}.", { done: stops.length - failed, all: stops.length, left: failed })
      : r.leg === 'linehaul' ? t('The boxes are at the hub.')
        : stops.length === 1 ? t('The stop is delivered.') : t('All {all} stops are delivered.', { all: stops.length })
    const then = next ? t('Next: run {run} from {place}.', { run: next.run_code, place: next.origin_name }) : t('That was your last run.')
    setStatus({ ok: true, text: `${t('Run {run} is finished.', { run: r.run_code })} ${how} ${then}` })
  }
  const deliver = (r, i, name) => { tap(r, 'delivered', { stop: i, received_by: name || null }); report(r, i, { delivered: true }) }
  const fail = (r, i, reason) => { tap(r, 'failed', { stop: i, reason }); report(r, i, { failed: true }) }

  // The server's newest copy, then whatever is still waiting to be sent on top of it
  const progress = r => ['PLANNED', 'DISPATCHED', 'COMPLETED'].indexOf(r.status) * 1000 + r.stops.filter(isDone).length
  const list = (runs.data || runs.previous || saved)
    .map(r => (local[r.id] && progress(local[r.id]) >= progress(r) ? local[r.id] : r))
    .map(r => queue.reduce(applyTap, r))
  const open = list.filter(r => r.status !== 'COMPLETED').sort((a, b) => (a.status === 'DISPATCHED' ? -1 : 0) - (b.status === 'DISPATCHED' ? -1 : 0))
  const done = list.filter(r => r.status === 'COMPLETED')
  const stopsLeft = open.reduce((n, r) => n + r.stops.filter(s => !isDone(s)).length, 0)
  const first = !runs.data && !runs.previous && !saved.length
  const noSignal = offline || Boolean(runs.error && !runs.data)

  return (
    <Page icon={<RouteIcon size={22} />} title={t('My runs')}
      intro={open.length ? t('{runs} {runs:run|runs} to drive, {stops} {stops:stop|stops} left.', { runs: open.length, stops: stopsLeft }) : t('Runs on your truck, stop by stop, in driving order.')}>
      <InstallButton />
      {first && runs.error && <ErrorBox message={runs.error} onRetry={runs.reload} />}
      {!first && noSignal && (
        <div role="status" className="notice is-warn" style={{ marginBottom: 14 }}>
          <CloudOff size={18} aria-hidden="true" />
          <span>{t('No connection right now.')} {waiting
            ? t("{n} {n:update is|updates are} saved on this phone and sent when you're back online.", { n: queue.length })
            : t('You can keep working: what you tap is saved on this phone and sent later.')}</span>
        </div>
      )}
      {error && <div role="alert" className="notice is-bad" style={{ marginBottom: 14 }}>{error}</div>}
      <Notice status={status} style={{ marginBottom: 14 }} />
      {first && runs.loading && <div className="skeleton" style={{ height: 160 }} />}
      {!first && open.length === 0 && (
        <Card><p className="muted" style={{ margin: 0 }}>{t('Nothing to drive right now. New runs show up here once the dispatcher plans them.')}</p></Card>
      )}
      <div className="run-cards">
        {open.map(r => <RunCard key={r.id} run={r} onStart={start} onDeliver={deliver} onFail={fail} />)}
      </div>
      {done.length > 0 && (
        <details className="driver-done">
          <summary>{t('{n} completed {n:run|runs}', { n: done.length })}</summary>
          <ul>
            {done.map(r => (
              <li key={r.id}>
                {t(r.stops.at(-1)?.delivered_at ? '{run} from {place}, {stops} {stops:stop|stops}, {boxes} boxes, finished {time}' : '{run} from {place}, {stops} {stops:stop|stops}, {boxes} boxes', {
                  run: r.run_code, place: r.origin_name, stops: r.stops.length, boxes: num(r.boxes), time: r.stops.at(-1)?.delivered_at && clock(r.stops.at(-1).delivered_at),
                })}
              </li>
            ))}
          </ul>
        </details>
      )}
    </Page>
  )
}
