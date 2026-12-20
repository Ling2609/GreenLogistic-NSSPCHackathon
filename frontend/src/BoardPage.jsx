import { useState } from 'react'
import { Link } from 'react-router-dom'
import { ClipboardList, Send, CheckCheck, Printer, Truck } from 'lucide-react'
import { apiFetch, useApi } from './api'
import { Page, Card, ErrorBox, Spinner } from './ui'
import { can, useAuth } from './auth'
import { optionNames, runStatus, rm, num } from './theme'

const legLabel = { direct: 'Delivery', linehaul: 'Farms to hub', lastmile: 'Hub to customers' }
const nextStep = { PLANNED: ['DISPATCHED', 'Send out'], DISPATCHED: ['COMPLETED', 'Mark delivered'] }
const json = (body) => ({ headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })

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

function RunsTable({ runs, manager, busy, onAdvance }) {
  return (
    <div className="table-wrap">
      <table className="table">
        <thead>
          <tr><th>Run</th><th>What</th><th>From</th><th>Stops</th><th>Truck</th><th className="num">Boxes</th><th className="num">km</th><th>Status</th><th><span className="sr-only">Action</span></th></tr>
        </thead>
        <tbody>
          {runs.map(r => {
            const done = r.stops.filter(s => s.delivered).length
            return (
              <tr key={r.id}>
                <td><strong>{r.run_code}</strong></td>
                <td>{legLabel[r.leg]}<div className="small muted">{r.destination_name}</div></td>
                <td>{r.leg === 'linehaul' ? r.pickups.map(p => p.name).join(', ') : r.origin_name}</td>
                <td className="stops-cell">{r.stops.map(s => s.name).join(', ')}</td>
                <td>{r.truck_id
                  ? <span className={`pill ${r.cold ? 'is-cold' : 'is-amb'}`}>{r.truck_id}</span>
                  : <span className="pill is-bad" title={`Add an available ${r.vehicle_name} on the Fleet page`}>No {r.vehicle_name}</span>}</td>
                <td className="num">{num(r.boxes)}</td>
                <td className="num">{num(r.km)}</td>
                <td>
                  <span className={`pill ${runStatus[r.status][1]}`}>{runStatus[r.status][0]}</span>
                  {r.status === 'DISPATCHED' && r.stops.length > 1 && <div className="small muted">{done} of {r.stops.length} stops</div>}
                </td>
                <td>{manager && nextStep[r.status] && (
                  <button type="button" className="btn btn-quiet btn-sm no-print" disabled={busy === r.id} aria-busy={busy === r.id} onClick={() => onAdvance(r)}>
                    {busy === r.id && <Spinner />} {nextStep[r.status][1]}
                  </button>
                )}</td>
              </tr>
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
  const latest = useApi('/api/dispatch/latest')
  const open = useApi('/api/runs/open')
  const orders = useApi('/api/orders')
  const [previewKey, setPreviewKey] = useState(0)
  const preview = useApi(manager ? `/api/dispatch/preview?k=${previewKey}` : null)
  const [option, setOption] = useState(null)
  const [busy, setBusy] = useState(null)
  const [status, setStatus] = useState(null)

  const counts = {}
  ;(orders.data || orders.previous || []).forEach(o => { counts[o.status] = (counts[o.status] || 0) + 1 })
  const plan = latest.data || latest.previous
  const older = (open.data || open.previous || []).filter(r => !plan || r.plan_id !== plan.id)
  const best = preview.data?.cheapest
  const chosen = option || best || 'B'
  const runs = plan?.runs || []
  const waiting = runs.filter(r => r.status === 'PLANNED' && r.truck_id)
  const rolling = runs.filter(r => r.status === 'DISPATCHED')

  const refresh = () => { latest.refresh(); open.refresh(); orders.refresh(); setPreviewKey(k => k + 1) }
  const run = async (fn, key) => {
    setBusy(key)
    setStatus(null)
    try {
      await fn()
      refresh()
    } catch (err) {
      setStatus({ ok: false, text: err.message })
    } finally {
      setBusy(null)
    }
  }

  const confirmAll = () => run(async () => {
    const r = await apiFetch('/api/orders/confirm-pending', { method: 'POST' })
    setStatus({ ok: true, text: r.message })
  }, 'confirm')

  const dispatch = () => run(async () => {
    const p = await apiFetch('/api/dispatch', { method: 'POST', ...json({ option: chosen, scenario: 'S0' }) })
    const noTruck = p.runs.filter(r => !r.truck_id).length
    setStatus({ ok: !noTruck, text: `Plan ${p.id} is ready: ${p.runs.length} truck runs.${noTruck ? ` ${noTruck} ${noTruck === 1 ? 'run has' : 'runs have'} no truck of the right type. Add or free up trucks on the Fleet page, then plan again.` : ' Send each run out when the truck leaves.'}` })
    setOption(null)
  }, 'dispatch')

  const advance = (r) => run(() => apiFetch(`/api/runs/${r.id}`, { method: 'PATCH', ...json({ status: nextStep[r.status][0] }) }), r.id)
  const sendAll = () => {
    if (!window.confirm(`Send out all ${waiting.length} planned runs now? Their orders show as on the road.`)) return
    run(async () => {
      for (const r of waiting) await apiFetch(`/api/runs/${r.id}`, { method: 'PATCH', ...json({ status: 'DISPATCHED' }) })
      setStatus({ ok: true, text: `Sent out ${waiting.length} runs.` })
    }, 'sendall')
  }

  const pending = counts.PENDING || 0
  const confirmed = counts.CONFIRMED || 0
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
              {confirmed ? (
                <>
                  <p>{confirmed} confirmed {confirmed === 1 ? 'order' : 'orders'} to plan. Pick how to send them:</p>
                  <div className="option-picks" role="radiogroup" aria-label="Distribution option">
                    {['A', 'B', 'C'].map(o => {
                      const s = preview.data?.options?.[o]
                      return (
                        <button key={o} type="button" role="radio" aria-checked={chosen === o} className="option-pick" onClick={() => setOption(o)}>
                          <span className="option-pick-name">{o}. {optionNames[o]}{best === o && <span className="pill is-ok">Cheapest</span>}</span>
                          <span className="small muted">{s ? `${rm(s.cost_rm)}, ${s.trucks} truck runs${s.unserved_boxes ? `, ${num(s.unserved_boxes)} boxes short` : ''}` : (preview.loading ? 'Working it out…' : '')}</span>
                        </button>
                      )
                    })}
                  </div>
                  <button type="button" className="btn" disabled={busy === 'dispatch'} aria-busy={busy === 'dispatch'} onClick={dispatch}>
                    {busy === 'dispatch' ? <Spinner /> : <Send size={17} aria-hidden="true" />} {busy === 'dispatch' ? 'Planning…' : `Plan ${confirmed} orders with ${optionNames[chosen].toLowerCase()}`}
                  </button>
                </>
              ) : <p className="muted">{plan ? 'Every confirmed order is on a plan.' : 'Confirm some orders first.'}</p>}
            </Step>
            <Step n={3} title="Send trucks out" state={stepState(3)}>
              {waiting.length || rolling.length ? (
                <>
                  <p>{waiting.length} {waiting.length === 1 ? 'run is' : 'runs are'} ready to leave, {rolling.length} on the road. Drivers can also start runs and mark stops delivered on their phones.</p>
                  {waiting.length > 0 && (
                    <button type="button" className="btn btn-sm" disabled={busy === 'sendall'} aria-busy={busy === 'sendall'} onClick={sendAll}>
                      {busy === 'sendall' ? <Spinner /> : <Truck size={15} aria-hidden="true" />} Send out all {waiting.length}
                    </button>
                  )}
                </>
              ) : <p className="muted">{plan ? 'All runs on this plan are done.' : 'Runs show here once you plan.'}</p>}
            </Step>
          </ol>
          {status && <div role="status" className={`notice ${status.ok ? 'is-ok' : 'is-bad'}`} style={{ marginTop: 14 }}>{status.text}</div>}
          {counts.UNSERVED > 0 && (
            <div className="notice is-warn" style={{ marginTop: 14 }}>
              {counts.UNSERVED} {counts.UNSERVED === 1 ? 'order' : 'orders'} couldn't be covered because no farm had enough supply. Find them under No supply on <Link to="/orders">Orders</Link>: confirm them again once farms have stock, or cancel them.
            </div>
          )}
        </Card>
      )}

      {latest.error && <ErrorBox message={latest.error} onRetry={latest.reload} />}
      {!plan && !latest.loading && !latest.error && <Card><p className="muted" style={{ margin: 0 }}>No truck plan yet.</p></Card>}
      {plan && (
        <Card flush title={`Plan ${plan.id}: ${optionNames[plan.option]}`}
          aside={<span className="plan-aside">{new Date(plan.created_at).toLocaleString()}, {rm(plan.summary.cost_rm)}, {plan.runs.length} runs
            <button type="button" className="btn btn-quiet btn-sm no-print" onClick={() => window.print()}><Printer size={14} aria-hidden="true" /> Print run sheet</button></span>}>
          <RunsTable runs={plan.runs} manager={manager} busy={busy} onAdvance={advance} />
        </Card>
      )}
      {older.length > 0 && (
        <Card flush title="Still open from earlier plans" aside={`${older.length} runs`}>
          <RunsTable runs={older} manager={manager} busy={busy} onAdvance={advance} />
        </Card>
      )}
    </Page>
  )
}
