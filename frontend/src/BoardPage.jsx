import { Fragment, useState } from 'react'
import { Link } from 'react-router-dom'
import { ClipboardList, FileText, Send, CheckCheck, Printer, Truck, Undo2 } from 'lucide-react'
import { apiFetch, jsonBody, useApi, useAutoRefresh } from './api'
import { Page, Card, ErrorBox, Spinner, Notice } from './ui'
import StopDetails from './StopDetails'
import { can, useAuth } from './auth'
import { optionNames, optionHints, runStatus, rm, num, clock, dayName, today } from './theme'

const legLabel = { direct: 'Delivery', linehaul: 'Farms to hub', lastmile: 'Hub to customers' }
const nextStep = { PLANNED: ['DISPATCHED', 'Send out'], DISPATCHED: ['COMPLETED', 'Mark delivered'] }

// Trucks that could take a run: the planned type, or any other that is cold enough and big enough
function trucksFor(run, trucks, types) {
  return trucks.filter(t => {
    if (t.status !== 'AVAILABLE') return false
    const v = types[t.vehicle_type_id]
    return t.vehicle_type_id === run.vehicle_type_id || (v && (!run.cold || Number(v.cold)) && v.capacity_boxes >= run.boxes)
  })
}

// Runs whose truck won't be back in time: it has other runs first, and they take longer than this one can wait
function tooLate(runs) {
  const busy = {}
  const late = new Set()
  for (const r of runs) {
    if (r.status === 'COMPLETED' || !r.truck_id) continue
    const slot = `${r.truck_id} ${r.for_day}` // tomorrow's runs don't wait for today's
    if (r.status === 'PLANNED' && r.leave_within_h != null && r.leave_within_h >= 0 && (busy[slot] || 0) > r.leave_within_h) late.add(r.id)
    busy[slot] = (busy[slot] || 0) + r.hours
  }
  return late
}

function TruckCell({ run, fleet, busy, onPick }) {
  if (!fleet || run.status !== 'PLANNED') {
    return run.truck_id
      ? <span className={`pill ${run.cold ? 'is-cold' : 'is-amb'}`}>{run.truck_id}</span>
      : <span className="pill is-bad">No truck</span>
  }
  const choices = trucksFor(run, fleet.trucks, fleet.types)
  const gone = run.truck_id && !choices.some(t => t.truck_id === run.truck_id)
  return (
    <>
      <select className={`input truck-pick no-print ${run.truck_id && !gone ? '' : 'is-missing'}`} aria-label={`Truck for run ${run.run_code}`}
        value={run.truck_id || ''} disabled={busy} onChange={e => onPick(run, e.target.value || null)}>
        <option value="">{choices.length ? 'Pick a truck' : `No ${run.vehicle_name} free`}</option>
        {gone && <option value={run.truck_id}>{run.truck_id} (not available)</option>}
        {choices.map(t => <option key={t.truck_id} value={t.truck_id}>{t.truck_id}{t.vehicle_type_id === run.vehicle_type_id ? '' : `, ${fleet.types[t.vehicle_type_id].vehicle_name}`}</option>)}
      </select>
      <span className="print-only">{run.truck_id || 'No truck'}</span>
    </>
  )
}

function Step({ n, title, state, children }) {
  return (
    <li className={`step is-${state}`}>
      <span className="step-n" aria-hidden="true" key={state === 'done' ? 'done' : 'n'}>{state === 'done' ? '✓' : n}</span>
      <div className="step-body">
        <h3>{title}</h3>
        {children}
      </div>
    </li>
  )
}

// One stop at a time, for a driver who reports by phone call instead of in the app
function StopsPanel({ run, busy, onStop }) {
  const [drafts, setDrafts] = useState({})
  return (
    <ol className="driver-stops board-stops">
      {run.stops.map((s, i) => (
        <li key={i} className={s.delivered || s.failed ? 'is-done' : ''}>
          <span className="stop-n" aria-hidden="true">{s.failed ? '!' : s.delivered ? '✓' : i + 1}</span>
          <div className="driver-stop-body">
            <strong>{s.name}</strong>
            <span className="small muted">{(s.lines || []).map(l => `${num(l.boxes)} ${l.name}`).join(', ')}{s.phone && `, ${s.phone}`}</span>
            {s.delivered && <span className="small muted">Delivered{s.delivered_at && ` at ${clock(s.delivered_at)}`}{s.received_by && `, received by ${s.received_by}`}</span>}
            {s.failed && <span className="small is-bad-text">Not delivered: {s.reason}</span>}
          </div>
          {!s.delivered && !s.failed && run.status === 'DISPATCHED' && (
            <div className="driver-stop-actions">
              <button type="button" className="btn btn-quiet btn-sm" disabled={busy} onClick={() => onStop(run, s, i, 'delivered', {})}>Delivered<span className="sr-only"> to {s.name}</span></button>
            </div>
          )}
          {!s.failed && !s.returned && (run.status === 'DISPATCHED' || s.delivered) && (
            <StopDetails id={`b-${run.id}-${i}`} stop={s} draft={drafts[i]} onDraft={d => setDrafts(x => ({ ...x, [i]: d }))}
              onDeliver={(name, short) => onStop(run, s, i, 'delivered', { received_by: name || null, ...(short && { returned: Object.fromEntries(short.returned.map(x => [x.sku_id, x.boxes])), reason: short.reason }) })}
              onFail={reason => onStop(run, s, i, 'failed', { reason })} />
          )}
        </li>
      ))}
    </ol>
  )
}

function RunsTable({ runs, late, manager, fleet, busy, onAdvance, onPick, onStop }) {
  const [opened, setOpened] = useState(null) // the run whose stops are shown
  return (
    <div className="table-wrap">
      <table className="table table-cards runs-table">
        <thead>
          <tr><th>Run</th><th>What</th><th>From</th><th>Stops</th><th>Truck</th><th className="num">Boxes</th><th className="num">km</th><th className="num">Leave within</th><th>Status</th><th><span className="sr-only">Action</span></th></tr>
        </thead>
        <tbody>
          {runs.map(r => {
            const done = r.stops.filter(s => s.delivered || s.failed).length
            const failed = r.stops.filter(s => s.failed)
            const short = r.stops.filter(s => s.returned)
            return (
              <Fragment key={r.id}>
              <tr>
                <td><strong>{r.run_code}</strong></td>
                <td data-label="What">{legLabel[r.leg]}<div className="small muted">{r.destination_name}</div></td>
                <td data-label="From">{r.leg === 'linehaul' ? r.pickups.map(p => p.name).join(', ') : r.origin_name}</td>
                <td className="stops-cell" data-label="Stops">{r.stops.map(s => s.name).join(', ')}</td>
                <td data-label="Truck"><TruckCell run={r} fleet={manager ? fleet : null} busy={busy === r.id} onPick={onPick} /></td>
                <td className="num" data-label="Boxes">{num(r.boxes)}</td>
                <td className="num" data-label="km">{num(r.km)}</td>
                <td className="num" data-label="Leave within">{r.status !== 'PLANNED' || r.leave_within_h == null ? <span className="muted">-</span>
                  : r.leave_within_h < 0 ? <span className="pill is-bad">Will be late</span> : `${num(r.leave_within_h)} h`}
                  {late.has(r.id) && <div className="small is-bad-text late-note">{r.truck_id} is back too late</div>}</td>
                <td data-label="Status" className="card-first">
                  <span className={`pill ${runStatus[r.status][1]}`}>{runStatus[r.status][0]}</span>
                  {r.status === 'DISPATCHED' && r.stops.length > 1 && <div className="small muted">{done} of {r.stops.length} stops</div>}
                  {failed.map((s, i) => <div key={i} className="small is-bad-text">{s.name}: {s.reason}</div>)}
                  {short.map((s, i) => <div key={i} className="small is-bad-text">{s.name} sent back {s.returned.map(x => `${num(x.boxes)} ${x.name}`).join(', ')}: {s.returned_reason}</div>)}
                </td>
                <td className="row-actions">{manager && r.leg !== 'linehaul' && r.status !== 'PLANNED' && (
                  <button type="button" className="btn btn-quiet btn-sm no-print" aria-expanded={opened === r.id} onClick={() => setOpened(opened === r.id ? null : r.id)}>Stops<span className="sr-only"> of run {r.run_code}</span></button>
                )}{manager && nextStep[r.status] && (
                  <button type="button" className="btn btn-quiet btn-sm no-print" disabled={busy === r.id || (r.status === 'PLANNED' && !r.truck_id)} aria-busy={busy === r.id} onClick={() => onAdvance(r)}>
                    {busy === r.id && <Spinner />} {r.status === 'DISPATCHED' && r.leg === 'linehaul' ? 'Mark arrived' : nextStep[r.status][1]}
                  </button>
                )}</td>
              </tr>
              {opened === r.id && <tr className="stops-row no-print"><td colSpan={10}><StopsPanel run={r} busy={busy === r.id} onStop={onStop} /></td></tr>}
              </Fragment>
            )
          })}
        </tbody>
      </table>
    </div>
  )
}

// Today's dispatch: confirm orders, plan them onto trucks, send the trucks out, follow them to delivery.
export default function BoardPage() {
  const { user } = useAuth()
  const manager = can.manage(user)
  const open = useApi('/api/dispatch/open')
  const orders = useApi('/api/orders')
  const trucks = useApi('/api/trucks')
  const catalog = useApi('/api/catalog')
  const settings = useApi(manager ? '/api/settings' : null)
  const [pickedDay, setDay] = useState('')
  const day = pickedDay && pickedDay >= today() ? pickedDay : today()
  const [previewKey, setPreviewKey] = useState(0)
  const preview = useApi(manager ? `/api/dispatch/preview?day=${day}&k=${previewKey}` : null)
  const [option, setOption] = useState(null)
  const [busy, setBusy] = useState(null)
  const [status, setStatus] = useState(null)

  const counts = {}
  ;(orders.data || orders.previous || []).forEach(o => { counts[o.status] = (counts[o.status] || 0) + 1 })
  // Every plan with trucks still to finish, the earliest day first, then today's finished ones
  const plans = open.data || open.previous || []
  const [printing, setPrinting] = useState(null)
  const best = preview.data?.cheapest
  const chosen = option || best || 'B'
  const runs = plans.flatMap(p => p.runs)
  const waiting = runs.filter(r => r.status === 'PLANNED' && r.truck_id)
  const rolling = runs.filter(r => r.status === 'DISPATCHED')

  const fleet = trucks.data && catalog.data
    ? { trucks: trucks.data, types: Object.fromEntries(catalog.data.vehicles.map(v => [v.vehicle_type_id, v])) } : null
  const late = tooLate([...runs].sort((a, b) => (b.status === 'DISPATCHED') - (a.status === 'DISPATCHED')))
  const noTrucks = runs.filter(r => r.status === 'PLANNED' && !r.truck_id).length

  useAutoRefresh(() => { open.refresh(); orders.refresh() })
  const refresh = () => { open.refresh(); orders.refresh(); setPreviewKey(k => k + 1) }
  const run = async (fn, key) => {
    setBusy(key)
    setStatus(null)
    try {
      await fn()
    } catch (err) {
      setStatus({ ok: false, text: err.message })
    } finally {
      setBusy(null)
      refresh() // after an error too: someone else may have changed the plan
    }
  }

  const confirmAll = () => run(async () => {
    const r = await apiFetch('/api/orders/confirm-pending', { method: 'POST' })
    setStatus({ ok: true, text: r.message })
  }, 'confirm')

  const dispatch = () => run(async () => {
    const p = await apiFetch('/api/dispatch', jsonBody('POST', { option: chosen, scenario: 'S0', day }))
    const noTruck = p.runs.filter(r => !r.truck_id).length
    setStatus({ ok: !noTruck, text: `Plan ${p.id} is ready${day === today() ? '' : ` for ${dayName(day)}`}: ${p.runs.length} truck runs.${noTruck ? ` ${noTruck} ${noTruck === 1 ? 'run has' : 'runs have'} no truck of the right type. Pick another truck in the table below, or add one on the Fleet page.` : ' Send each run out when the truck leaves.'}` })
    setOption(null)
  }, 'dispatch')

  const advance = (r) => {
    const left = r.stops.filter(s => !s.delivered && !s.failed).length
    if (r.status === 'DISPATCHED' && r.leg !== 'linehaul'
      && !window.confirm(`Mark ${left === 1 ? 'the last open stop' : `all ${left} open stops`} of run ${r.run_code} as delivered? The boxes go on the customers' statements. If a stop failed or boxes came back, use Stops instead.`)) return
    if (r.status === 'PLANNED' && r.for_day > today() && !window.confirm(`Run ${r.run_code} is for ${dayName(r.for_day)}. Send it out now?`)) return
    move(r)
  }
  const stop = (r, s, i, what, body) => run(() => apiFetch(`/api/runs/${r.id}/stops/${i}/${what}`, jsonBody('POST', { ...body, key: s.key })), r.id)
  const print = (id) => { setPrinting(id); setTimeout(() => { window.print(); setPrinting(null) }) }
  const move = (r) => run(() => apiFetch(`/api/runs/${r.id}`, jsonBody('PATCH', { status: nextStep[r.status][0] })), r.id)
  const pickTruck = (r, truck_id) => run(() => apiFetch(`/api/runs/${r.id}/truck`, jsonBody('PUT', { truck_id })), r.id)
  const undo = (plan) => {
    if (!window.confirm(`Undo plan ${plan.id}? Its ${plan.runs.length} runs are removed and the orders go back to confirmed.`)) return
    run(async () => {
      const r = await apiFetch(`/api/dispatch/${plan.id}`, { method: 'DELETE' })
      setStatus({ ok: true, text: r.message })
    }, 'undo')
  }
  const isLater = (plan) => plan.for_day && plan.for_day > today()
  const sendAll = (plan) => {
    if (!window.confirm(`${isLater(plan) ? `This plan is for ${dayName(plan.for_day)}. ` : ''}Send out every run that can leave now? Their orders show as on the road.`)) return
    run(async () => {
      const r = await apiFetch(`/api/dispatch/${plan.id}/send`, { method: 'POST' })
      setStatus({
        ok: r.sent > 0,
        text: `${r.sent ? `Sent out ${r.sent} ${r.sent === 1 ? 'run' : 'runs'}.` : 'No run can leave yet.'}${r.held.length ? ` ${r.held.length} still ${r.held.length === 1 ? 'waits' : 'wait'}. ${r.held[0]}` : ''}`,
      })
    }, `send${plan.id}`)
  }

  const pending = counts.PENDING || 0
  const allConfirmed = (orders.data || orders.previous || []).filter(o => o.status === 'CONFIRMED')
  const confirmed = allConfirmed.filter(o => !o.deliver_on || o.deliver_on <= day).length
  const later = allConfirmed.length - confirmed
  const plan = plans.at(-1) // whether there is any plan yet
  const toSend = plans.filter(p => p.runs.some(r => r.status === 'PLANNED' && r.truck_id))
  const stepState = (n) => {
    if (n === 1) return pending ? 'now' : 'done'
    if (n === 2) return confirmed ? 'now' : (plan ? 'done' : 'later')
    return waiting.length || rolling.length ? 'now' : (plan ? 'done' : 'later')
  }

  return (
    <Page icon={<ClipboardList size={22} />} title="Today's dispatch"
      intro="Three steps: confirm the orders, plan them onto trucks, then send each truck out and follow it to delivery.">
      {manager && (
        <Card className="no-print">
          <ol className="steps">
            <Step n={1} title="Confirm orders" state={stepState(1)}>
              {pending
                ? <>
                    <p>{pending} {pending === 1 ? 'order is' : 'orders are'} waiting. Check them on <Link to="/orders">Orders</Link>, or confirm them all.</p>
                    <button type="button" className="btn btn-sm" disabled={busy === 'confirm'} aria-busy={busy === 'confirm'} onClick={confirmAll}>
                      {busy === 'confirm' ? <Spinner /> : <CheckCheck size={15} aria-hidden="true" />} Confirm all {pending}
                    </button>
                  </>
                : <p className="muted">Nothing waiting. New orders appear on <Link to="/orders">Orders</Link>.</p>}
            </Step>
            <Step n={2} title="Plan the trucks" state={stepState(2)}>
              {allConfirmed.length > 0 && (
                <div className="field plan-day">
                  <label htmlFor="plan-day">Trucks leave on</label>
                  <input id="plan-day" type="date" className="input" min={today()} value={day} onChange={e => { setDay(e.target.value); setOption(null) }} />
                </div>
              )}
              {confirmed ? (
                <>
                  <p>{confirmed} confirmed {confirmed === 1 ? 'order' : 'orders'} to plan{later > 0 && `, and ${later} more for later days`}. Pick how to send them:</p>
                  <div className="option-picks" role="radiogroup" aria-label="Distribution option">
                    {['A', 'B', 'C'].map(o => {
                      const s = preview.data?.options?.[o]
                      return (
                        <button key={o} type="button" role="radio" aria-checked={chosen === o} className="option-pick" onClick={() => setOption(o)}>
                          <span className="option-pick-name">{o}. {optionNames[o]}{best === o && <span className="pill is-ok">Cheapest</span>}</span>
                          <span className="small muted">{optionHints[o]}. {s ? `${rm(s.cost_rm)}, ${s.trucks} truck runs${s.unserved_boxes ? `, ${num(s.unserved_boxes)} boxes short` : ''}` : (preview.loading ? 'Working it out…' : '')}</span>
                        </button>
                      )
                    })}
                  </div>
                  <button type="button" className="btn" disabled={busy === 'dispatch'} aria-busy={busy === 'dispatch'} onClick={dispatch}>
                    {busy === 'dispatch' ? <Spinner /> : <Send size={17} aria-hidden="true" />} {busy === 'dispatch' ? 'Planning…' : `Plan ${confirmed} orders with ${optionNames[chosen].toLowerCase()}`}
                  </button>
                </>
              ) : <p className="muted">{later ? `Nothing to plan for ${dayName(day)}. ${later} confirmed ${later === 1 ? 'order is' : 'orders are'} for later days: pick a later day to plan ahead.` : plan ? 'Every confirmed order is on a plan.' : 'Confirm some orders first.'}</p>}
            </Step>
            <Step n={3} title="Send trucks out" state={stepState(3)}>
              {waiting.length || rolling.length ? (
                <>
                  <p>{waiting.length} {waiting.length === 1 ? 'run is' : 'runs are'} ready to leave, {rolling.length} on the road. Runs are listed in the order they should leave, most perishable first. A truck with several runs takes them one after another.</p>
                  {toSend.map(p => (
                    <button key={p.id} type="button" className={`btn btn-sm send-plan ${isLater(p) ? 'btn-quiet' : ''}`} disabled={busy === `send${p.id}`} aria-busy={busy === `send${p.id}`} onClick={() => sendAll(p)}>
                      {busy === `send${p.id}` ? <Spinner /> : <Truck size={15} aria-hidden="true" />} Send out all that can leave{toSend.length > 1 && ` on plan ${p.id}`}{isLater(p) && `, for ${dayName(p.for_day)}`}
                    </button>
                  ))}
                </>
              ) : <p className="muted">{plan ? 'All runs are done.' : 'Runs show here once you plan.'}</p>}
            </Step>
          </ol>
          <Notice status={status} style={{ marginTop: 14 }} />
          {noTrucks > 0 && (
            <div className="notice is-warn" style={{ marginTop: 14 }}>
              <span>{noTrucks} {noTrucks === 1 ? 'run has' : 'runs have'} no truck. Pick one in the table, or free one up on <Link to="/fleet">Fleet</Link>.</span>
            </div>
          )}
          {plans.flatMap(p => p.short_supply || []).filter((s, i, all) => all.findIndex(x => x.farm_id === s.farm_id && x.sku_id === s.sku_id && x.day === s.day) === i).map(s => (
            <div key={`${s.farm_id} ${s.sku_id} ${s.day}`} className="notice is-bad" style={{ marginTop: 14 }}>
              <span>{s.farm_name} lowered its supply of {s.sku_name} to {num(s.has)} {s.has === 1 ? 'box' : 'boxes'}, but trucks should collect {num(s.planned)} {dayName(s.day)}. Call the farm, then undo the plan and plan again, or cancel some orders.</span>
            </div>
          ))}
          {late.size > 0 && (
            <div className="notice is-warn" style={{ marginTop: 14 }}>
              <span>{late.size} {late.size === 1 ? 'run' : 'runs'} would arrive late because the truck has other runs first. Pick a freer truck, or add one on <Link to="/fleet">Fleet</Link>.</span>
            </div>
          )}
          {settings.data?.backup_due && (
            <div className="notice is-warn" style={{ marginTop: 14 }}>
              <span>{settings.data.last_backup_at ? 'The last backup is more than a week old.' : 'Nothing is backed up yet.'} Download one on <Link to="/setup">Setup</Link>, so a server problem can't lose your orders.</span>
            </div>
          )}
          {counts.FAILED > 0 && (
            <div className="notice is-bad" style={{ marginTop: 14 }}>
              <span>{counts.FAILED} {counts.FAILED === 1 ? 'order' : 'orders'} couldn't be delivered. Find them under Needs attention on <Link to="/orders">Orders</Link>: confirm them to try again, or cancel them.</span>
            </div>
          )}
          {counts.UNSERVED > 0 && (
            <div className="notice is-warn" style={{ marginTop: 14 }}>
              <span>{counts.UNSERVED} {counts.UNSERVED === 1 ? 'order' : 'orders'} couldn't be covered because no farm had enough supply. Find them under Needs attention on <Link to="/orders">Orders</Link>: confirm them again once farms have stock, or cancel them.</span>
            </div>
          )}
        </Card>
      )}

      {open.error && <ErrorBox message={open.error} onRetry={open.reload} />}
      {!plan && !open.loading && !open.error && <Card><p className="muted" style={{ margin: 0 }}>No truck plan yet.</p></Card>}
      {plans.map(p => (
        <Card key={p.id} flush className={printing && printing !== p.id ? 'no-print' : ''} title={`Plan ${p.id}: ${optionNames[p.option]}${isLater(p) ? `, for ${dayName(p.for_day)}` : ''}`}
          aside={<>
            <span className="plan-aside">{new Date(p.created_at).toLocaleString()}, {rm(p.summary.cost_rm)}, {p.runs.length} runs</span>
            <button type="button" className="btn btn-quiet btn-sm no-print" onClick={() => print(p.id)}><Printer size={14} aria-hidden="true" /> Print run sheet</button>
            {manager && <Link className="btn btn-quiet btn-sm no-print" to={`/delivery-notes/${p.id}`}><FileText size={14} aria-hidden="true" /> Delivery notes</Link>}
            {manager && p.runs.every(r => r.status === 'PLANNED') && <button type="button" className="btn btn-quiet btn-sm no-print" disabled={busy === 'undo'} aria-busy={busy === 'undo'} onClick={() => undo(p)}><Undo2 size={14} aria-hidden="true" /> Undo plan</button>}
          </>}>
          <RunsTable late={late} runs={p.runs} manager={manager} fleet={fleet} busy={busy} onAdvance={advance} onPick={pickTruck} onStop={stop} />
        </Card>
      ))}
    </Page>
  )
}
