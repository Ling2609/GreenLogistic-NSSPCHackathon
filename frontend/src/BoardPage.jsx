import { useState } from 'react'
import { ClipboardList, Send } from 'lucide-react'
import { apiFetch, useApi } from './api'
import { Page, Card, ErrorBox, Spinner, Stat } from './ui'
import { can, useAuth } from './auth'
import { optionNames, orderStatus, runStatus, rm, num } from './theme'

const legLabel = { direct: 'Delivery', linehaul: 'To hub', lastmile: 'From hub' }
const nextStep = { PLANNED: ['DISPATCHED', 'Send out'], DISPATCHED: ['COMPLETED', 'Mark completed'] }

// Today's dispatch: turn confirmed orders into truck runs and follow them to delivery.
export default function BoardPage() {
  const { user } = useAuth()
  const manager = can.manage(user)
  const latest = useApi('/api/dispatch/latest')
  const orders = useApi('/api/orders')
  const [option, setOption] = useState('B')
  const [busy, setBusy] = useState(null)
  const [status, setStatus] = useState(null)

  const counts = {}
  orders.data?.forEach(o => { counts[o.status] = (counts[o.status] || 0) + 1 })
  const plan = latest.data

  const run = async (fn, key) => {
    setBusy(key)
    setStatus(null)
    try {
      await fn()
      latest.reload()
      orders.reload()
    } catch (err) {
      setStatus({ ok: false, text: err.message })
    } finally {
      setBusy(null)
    }
  }

  const dispatch = () => run(async () => {
    const p = await apiFetch('/api/dispatch', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ option, scenario: 'S0' }) })
    const noTruck = p.runs.filter(r => !r.truck_id).length
    setStatus({ ok: true, text: `Plan ${p.id} created with ${p.runs.length} runs.${noTruck ? ` ${noTruck} runs have no truck of the right type yet. Add trucks on the Fleet page.` : ''}` })
  }, 'dispatch')

  const advance = (r) => run(() => apiFetch(`/api/runs/${r.id}`, {
    method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ status: nextStep[r.status][0] }),
  }), r.id)

  return (
    <Page icon={<ClipboardList size={22} />} title="Today's dispatch"
      intro="Confirmed orders become truck runs. Send each run out when it leaves and mark it completed when it's delivered; the orders follow along.">
      <div className="board-stats">
        {['PENDING', 'CONFIRMED', 'PLANNED', 'DISPATCHED', 'DELIVERED', 'UNSERVED'].map(k => (
          <Stat key={k} label={orderStatus[k][0]} value={num(counts[k] || 0)} hint="order lines" tone={k === 'UNSERVED' && counts[k] ? 'warn' : undefined} />
        ))}
      </div>

      {manager && (
        <Card title="Plan the confirmed orders">
          <div className="form-actions">
            <div className="segmented" role="group" aria-label="Distribution option" style={{ minWidth: 300 }}>
              {['A', 'B', 'C'].map(o => (
                <button key={o} type="button" className="segment" aria-pressed={option === o} onClick={() => setOption(o)}>{o}<small>{optionNames[o]}</small></button>
              ))}
            </div>
            <button type="button" className="btn" disabled={busy === 'dispatch' || !counts.CONFIRMED} aria-busy={busy === 'dispatch'} onClick={dispatch}>
              {busy === 'dispatch' ? <Spinner /> : <Send size={17} aria-hidden="true" />} {busy === 'dispatch' ? 'Planning…' : `Plan ${counts.CONFIRMED || 0} confirmed orders`}
            </button>
            {!counts.CONFIRMED && <span className="small muted">Confirm orders on the Orders page first.</span>}
          </div>
          {status && <div role="status" className={`notice ${status.ok ? 'is-ok' : 'is-bad'}`} style={{ marginTop: 12 }}>{status.text}</div>}
        </Card>
      )}

      {latest.error && <ErrorBox message={latest.error} onRetry={latest.reload} />}
      {latest.data === null && !latest.loading && <Card><p className="muted" style={{ margin: 0 }}>No dispatch plan yet.</p></Card>}
      {plan && (
        <Card flush title={`Plan ${plan.id}: ${optionNames[plan.option]}`}
          aside={`${new Date(plan.created_at).toLocaleString()} · ${rm(plan.summary.cost_rm)} · ${plan.runs.length} runs`}>
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr><th>Run</th><th>Leg</th><th>From</th><th>To</th><th>Truck</th><th>Stops</th><th className="num">Boxes</th><th className="num">km</th><th>Status</th><th><span className="sr-only">Action</span></th></tr>
              </thead>
              <tbody>
                {plan.runs.map(r => (
                  <tr key={r.id}>
                    <td><strong>{r.run_code}</strong></td>
                    <td>{legLabel[r.leg]}</td>
                    <td>{r.origin_id}</td>
                    <td>{r.destination}</td>
                    <td>{r.truck_id ? <span className={`pill ${r.cold ? 'is-cold' : 'is-amb'}`}>{r.truck_id}</span> : <span className="pill is-bad">No {r.vehicle_type_id}</span>}</td>
                    <td>{r.stops.map(s => s.customer_id).join(', ')}</td>
                    <td className="num">{num(r.boxes)}</td>
                    <td className="num">{num(r.km)}</td>
                    <td><span className={`pill ${runStatus[r.status][1]}`}>{runStatus[r.status][0]}</span></td>
                    <td>{manager && nextStep[r.status] && (
                      <button type="button" className="btn btn-quiet btn-sm" disabled={busy === r.id} aria-busy={busy === r.id} onClick={() => advance(r)}>
                        {busy === r.id && <Spinner />} {nextStep[r.status][1]}
                      </button>
                    )}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}
    </Page>
  )
}
