import { useState } from 'react'
import { Sprout, Warehouse, Printer, Snowflake, Save, PackageCheck, Send } from 'lucide-react'
import { apiFetch, jsonBody, useApi, useAutoRefresh } from './api'
import { perProduct } from './handOver'
import { Page, Card, ErrorBox, Spinner, Stat, Notice } from './ui'
import { runStatus, num, dayName, today } from './theme'
import { useAuth } from './auth'
import { locale, t } from './i18n'
import { ForecastCard } from './ForecastCard'

const loadLine = (lines) => perProduct(lines).map(l => `${num(l.boxes)} ${l.name}`).join(', ')

function NoPlan({ kind }) {
  return (
    <Card>
      <p className="muted" style={{ margin: 0 }}>
        {kind === 'farm' ? t("No truck plan yet. Once the dispatcher plans today's orders, what to pack for each truck shows up here.")
          : t("No truck plan yet. Once the dispatcher plans today's orders, the trucks coming in and going out show up here.")}
      </p>
    </Card>
  )
}

function RunHead({ r, children }) {
  return (
    <div className="site-run-head">
      <div>
        <h3>{r.truck_id ? t('{run}, truck {truck}', { run: r.run_code, truck: r.truck_id }) : r.run_code}</h3>
        <p className="small muted">{r.vehicle_name}{children}</p>
        {r.for_day && r.status === 'PLANNED' && r.for_day !== today() && <p className="small is-bad-text">{r.for_day > today() ? t('Leaves {day}', { day: dayName(r.for_day) }) : t('Should have left already')}</p>}
      </div>
      <div className="driver-run-tags">
        {r.cold && <span className="pill is-cold"><Snowflake size={13} aria-hidden="true" /> {t('Cold')}</span>}
        <span className={`pill ${runStatus[r.status][1]}`}>{t(runStatus[r.status][0])}</span>
      </div>
    </div>
  )
}

const boxesIn = (runs) => runs.reduce((n, r) => n + r.boxes, 0)
// What still has to happen today, first; then later days; then what's done
const byUrgency = (first) => (a, b) => (b.status === first) - (a.status === first) || String(a.for_day).localeCompare(String(b.for_day)) || a.id - b.id
const isLater = (r) => Boolean(r.for_day) && r.for_day > today()

function FarmLoads({ site }) {
  const waiting = site.loads.filter(l => l.status === 'PLANNED')
  const now = waiting.filter(l => !isLater(l))
  const later = waiting.length - now.length
  const packing = perProduct(now.flatMap(l => l.load.lines))
  return (
    <>
      <div className="board-stats site-stats">
        <Stat label={t('Trucks to load')} value={num(now.length)} hint={later ? t('{n} more on later days', { n: later }) : t('{n} already left', { n: site.loads.length - waiting.length })} />
        <Stat label={t('Boxes to pack')} value={num(boxesIn(packing))} hint={packing.map(l => `${num(l.boxes)} ${l.name}`).join(', ') || t('Nothing today')} span />
      </div>
      {site.loads.length === 0 && <Card><p className="muted" style={{ margin: 0 }}>{t('No trucks collect from {place} on the current plan.', { place: site.name })}</p></Card>}
      <div className="run-cards site-run-grid">
        {[...site.loads].sort(byUrgency('PLANNED')).map(l => (
          <Card key={l.id} className="site-run">
            <RunHead r={l}>
              {l.leg === 'linehaul'
                ? `, ${t("collecting at {n} {n:farm|farms} (you're stop {i}) for {place}", { n: l.pickup_count, i: l.pickup_order, place: l.destination_name })}`
                : `, ${t('delivering to {n} {n:customer|customers} in {place}', { n: l.stops.length, place: l.destination_name })}`}
            </RunHead>
            <table className="table site-load">
              <thead><tr><th>{t('Product')}</th><th className="num">{t('Boxes to load')}</th></tr></thead>
              <tbody>
                {l.load.lines.map(x => <tr key={x.sku_id}><td>{x.name}</td><td className="num"><strong>{num(x.boxes)}</strong></td></tr>)}
              </tbody>
            </table>
            {l.leg !== 'linehaul' && <p className="small muted" style={{ margin: '10px 0 0' }}>{t('Drops: {stops}', { stops: l.stops.map(s => s.name).join(', ') })}</p>}
          </Card>
        ))}
      </div>
    </>
  )
}

// The hub counted fewer boxes than the truck should have brought
function MissingBoxes({ run, busy, onReport }) {
  const [missing, setMissing] = useState({})
  const [why, setWhy] = useState('')
  const lines = perProduct(run.stops.at(-1).lines)
  const counts = Object.fromEntries(lines.map(l => [l.sku_id, Number(missing[l.sku_id]) || 0]).filter(([, n]) => n > 0))
  const valid = Object.keys(counts).length > 0 && lines.every(l => Number.isInteger(counts[l.sku_id] || 0) && (counts[l.sku_id] || 0) <= l.boxes)
  return (
    <details className="stop-details no-print">
      <summary>{t('Fewer boxes arrived?')}</summary>
      <div className="stop-short-lines">
        {lines.map(l => (
          <div key={l.sku_id} className="field">
            <label htmlFor={`m-${run.id}-${l.sku_id}`}>{t('{product} missing, of {n}', { product: l.name, n: num(l.boxes) })}</label>
            <input id={`m-${run.id}-${l.sku_id}`} className="input" type="number" min="0" max={l.boxes} step="1" inputMode="numeric" placeholder="0" value={missing[l.sku_id] ?? ''} onChange={e => setMissing({ ...missing, [l.sku_id]: e.target.value })} />
          </div>
        ))}
      </div>
      <div className="stop-details-row">
        <div className="field">
          <label htmlFor={`m-${run.id}-why`}>{t('What happened')}</label>
          <input id={`m-${run.id}-why`} className="input" maxLength={120} placeholder={t('Left behind at the farm')} value={why} onChange={e => setWhy(e.target.value)} />
        </div>
        <button type="button" className="btn btn-sm" disabled={!valid || !why.trim() || busy} onClick={() => onReport(run, counts, why.trim())}>{t('Report missing boxes')}</button>
      </div>
      <p className="small muted" style={{ margin: '8px 0 0' }}>{t('They come off the last deliveries, and the dispatcher sees which orders are short.')}</p>
    </details>
  )
}

function HubRuns({ site, onChange }) {
  const [busy, setBusy] = useState(null)
  const [status, setStatus] = useState(null)
  const report = async (r, missing, reason) => {
    setBusy(r.id)
    setStatus(null)
    try {
      await apiFetch(`/api/runs/${r.id}/missing`, jsonBody('POST', { missing, reason }))
      setStatus({ ok: true, text: t('Saved. The deliveries below now carry what you have.') })
    } catch (err) {
      setStatus({ ok: false, text: err.message })
    } finally {
      setBusy(null)
      onChange()
    }
  }
  const move = async (r, to, text) => {
    setBusy(r.id)
    setStatus(null)
    try {
      await apiFetch(`/api/runs/${r.id}`, jsonBody('PATCH', { status: to }))
      setStatus({ ok: true, text })
    } catch (err) {
      setStatus({ ok: false, text: err.message })
    } finally {
      setBusy(null)
      onChange() // after an error too: someone else may have changed the run
    }
  }
  if (!site.inbound.length && !site.outbound.length) {
    return (
      <Card>
        <p className="muted" style={{ margin: 0 }}>
          {t('The current plan sends trucks straight from the farms to customers, so nothing passes through {place}. Trucks show up here when the dispatcher plans with hubs.', { place: site.name })}
        </p>
      </Card>
    )
  }
  const coming = site.inbound.filter(r => r.status !== 'COMPLETED' && !isLater(r))
  const leaving = site.outbound.filter(r => r.status === 'PLANNED' && !isLater(r))
  return (
    <>
      <div className="board-stats site-stats">
        <Stat label={t('Trucks coming in')} value={num(coming.length)} hint={t('{n} boxes to unload and sort', { n: num(boxesIn(coming)) })} />
        <Stat label={t('Trucks going out')} value={num(leaving.length)} hint={t('{n} boxes to load', { n: num(boxesIn(leaving)) })} />
      </div>
      <Notice status={status} style={{ marginBottom: 16 }} />
      <h2 className="site-section">{t('Coming in from farms')}</h2>
      {site.inbound.length === 0 && <p className="muted">{t('No trucks are bringing produce to {place} on this plan.', { place: site.name })}</p>}
      <div className="run-cards site-run-grid">
        {[...site.inbound].sort(byUrgency('DISPATCHED')).map(r => (
          <Card key={r.id} className="site-run">
            <RunHead r={r}>, {t('{n} boxes', { n: num(r.boxes) })}</RunHead>
            <table className="table site-load">
              <thead><tr><th>{t('From')}</th><th>{t('Products')}</th></tr></thead>
              <tbody>{r.pickups.map(p => <tr key={p.farm_id}><td>{p.name}</td><td>{loadLine(p.lines)}</td></tr>)}</tbody>
            </table>
            {(r.status === 'DISPATCHED' || (r.status === 'PLANNED' && !isLater(r))) && (
              <>
                {r.status === 'PLANNED' && <p className="small muted">{t("The driver hasn't started this run on their phone. You can check it in once it's here.")}</p>}
                <button type="button" className={`btn site-run-action no-print ${r.status === 'PLANNED' ? 'btn-quiet' : ''}`} disabled={busy === r.id} aria-busy={busy === r.id}
                  onClick={() => move(r, 'COMPLETED', r.truck_id ? t('Truck {truck} checked in with {n} boxes.', { truck: r.truck_id, n: num(r.boxes) }) : t('{n} boxes checked in.', { n: num(r.boxes) }))}>
                  {busy === r.id ? <Spinner /> : <PackageCheck size={16} aria-hidden="true" />} {t('Boxes received')}
                </button>
              </>
            )}
            {r.stops.at(-1).missing
              ? <p className="small is-bad-text">{t('Missing: {boxes}. {reason}', { boxes: loadLine(r.stops.at(-1).missing), reason: r.stops.at(-1).missing_reason })}</p>
              : r.status === 'COMPLETED' && <MissingBoxes run={r} busy={busy === r.id} onReport={report} />}
          </Card>
        ))}
      </div>
      <h2 className="site-section">{t('Going out to customers')}</h2>
      {site.outbound.length === 0 && <p className="muted">{t('No deliveries leave {place} on this plan.', { place: site.name })}</p>}
      <div className="run-cards site-run-grid">
        {[...site.outbound].sort(byUrgency('PLANNED')).map(r => (
          <Card key={r.id} className="site-run">
            <RunHead r={r}>, {t('{n} boxes for {place}', { n: num(r.boxes), place: r.destination_name })}</RunHead>
            <ol className="stop-list">
              {r.stops.map((s, i) => (
                <li key={i}><span className="stop-n">{i + 1}</span><span><strong>{s.name}</strong>, {loadLine(s.lines)}</span></li>
              ))}
            </ol>
            {r.status === 'PLANNED' && r.truck_id && (
              <button type="button" className="btn site-run-action no-print" disabled={busy === r.id} aria-busy={busy === r.id}
                onClick={() => move(r, 'DISPATCHED', t('Truck {truck} is on its way with {n} boxes.', { truck: r.truck_id, n: num(r.boxes) }))}>
                {busy === r.id ? <Spinner /> : <Send size={16} aria-hidden="true" />} {t('Loaded, send out')}
              </button>
            )}
          </Card>
        ))}
      </div>
    </>
  )
}

function SupplyCard() {
  const supply = useApi('/api/farm/supply')
  useAutoRefresh(supply.refresh)
  const [edits, setEdits] = useState({})
  const [busy, setBusy] = useState(null)
  const [status, setStatus] = useState(null)
  const data = supply.data || supply.previous

  const save = async (sku) => {
    setBusy(sku)
    setStatus(null)
    try {
      const r = await apiFetch('/api/farm/supply', jsonBody('PATCH', { sku_id: sku, daily_capacity_boxes: Number(edits[sku]) }))
      setEdits(e => { const n = { ...e }; delete n[sku]; return n })
      const [day, boxes] = Object.entries(r.already_promised)[0] || []
      setStatus(day
        ? { ok: false, text: t('Saved, but trucks are already planned to collect {boxes} boxes {day}. Call the dispatcher, who can see this too.', { boxes: num(boxes), day: dayName(day) }) }
        : { ok: true, text: t('Saved. The next plan uses the new amount.') })
      supply.refresh()
    } catch (err) {
      setStatus({ ok: false, text: err.message })
    } finally {
      setBusy(null)
    }
  }

  return (
    <Card flush title={t('What you can send')} aside={t('Boxes a day')}>
      {supply.error && <div style={{ padding: '0 22px 22px' }}><ErrorBox message={supply.error} onRetry={supply.reload} /></div>}
      {data && (
        <div className="table-wrap">
          <table className="table table-cards supply-table">
            <thead><tr><th>{t('Product')}</th><th className="num">{t('Boxes a day')}</th><th><span className="sr-only">{t('Save')}</span></th></tr></thead>
            <tbody>
              {data.products.map(p => {
                const value = edits[p.sku_id] ?? String(p.daily_capacity_boxes)
                const changed = edits[p.sku_id] !== undefined && Number(edits[p.sku_id]) !== p.daily_capacity_boxes
                return (
                  <tr key={p.sku_id}>
                    <td><label htmlFor={`sup-${p.sku_id}`}>{p.sku_name}</label></td>
                    <td className="num" data-label={t('Boxes a day')}>
                      <input id={`sup-${p.sku_id}`} className="input input-num" type="number" min="0" step="1" inputMode="numeric" value={value}
                        onChange={e => setEdits({ ...edits, [p.sku_id]: e.target.value })}
                        onKeyDown={e => { if (e.key === 'Enter' && changed) save(p.sku_id) }} />
                    </td>
                    <td className="row-actions">
                      <button type="button" className="btn btn-sm" disabled={!changed || value === '' || !(Number.isInteger(Number(value)) && Number(value) >= 0) || busy === p.sku_id} aria-busy={busy === p.sku_id} onClick={() => save(p.sku_id)}>
                        {busy === p.sku_id ? <Spinner /> : <Save size={14} aria-hidden="true" />} {t('Save')}
                      </button>
                    </td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      )}
      <Notice status={status} style={{ margin: '0 22px 22px' }} />
      <p className="small muted" style={{ margin: '0 22px 20px' }}>{t('Set 0 when a product is out. A short harvest or a hail day? Lower it here before the dispatcher plans.')}</p>
    </Card>
  )
}

// Farm managers: what to pack for each truck, and how much they can send.
// Hub operators: trucks arriving from farms and trucks leaving for customers.
export default function SitePage() {
  const { user } = useAuth()
  const today = useApi('/api/site/today')
  useAutoRefresh(today.refresh)
  const farm = user.role === 'farm_manager'
  const data = today.data || today.previous
  return (
    <Page icon={farm ? <Sprout size={22} /> : <Warehouse size={22} />} title={data ? data.name : t(farm ? 'My farm' : 'My hub')}
      intro={farm ? t('What to pack for each truck on the current plan, and how many boxes you can send.') : t('Trucks bringing produce in from farms, and trucks taking it out to customers, on the current plan.')}>
      {today.error && <ErrorBox message={today.error} onRetry={today.reload} />}
      {!data && !today.error && <div className="skeleton" style={{ height: 140 }} />}
      {data && (
        <>
          <div className="site-plan-line">
            <span className="small muted">
              {data.plan ? t('Plan {id}, made {time}', { id: data.plan.id, time: new Date(data.plan.created_at).toLocaleString(locale()) }) : ''}
            </span>
            {data.plan && <button type="button" className="btn btn-quiet btn-sm no-print" onClick={() => window.print()}><Printer size={14} aria-hidden="true" /> {t('Print')}</button>}
            <button type="button" className="btn btn-quiet btn-sm no-print" onClick={today.refresh}>{t('Refresh')}</button>
          </div>
          {!data.plan ? <NoPlan kind={data.kind} /> : (farm ? <FarmLoads site={data} /> : <HubRuns site={data} onChange={today.refresh} />)}
        </>
      )}
      {farm && <SupplyCard />}
      {farm && <ForecastCard mine />}
    </Page>
  )
}
