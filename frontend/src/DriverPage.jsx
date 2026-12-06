import { useState } from 'react'
import { Route as RouteIcon } from 'lucide-react'
import { apiFetch, useApi } from './api'
import { Page, Card, ErrorBox, Spinner } from './ui'
import { runStatus, num } from './theme'

const nextStep = { PLANNED: ['DISPATCHED', 'Start this run'], DISPATCHED: ['COMPLETED', 'All stops delivered'] }

export default function DriverPage() {
  const runs = useApi('/api/runs/mine')
  const [busy, setBusy] = useState(null)
  const [error, setError] = useState('')

  const advance = async (r) => {
    setBusy(r.id)
    setError('')
    try {
      await apiFetch(`/api/runs/${r.id}`, { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ status: nextStep[r.status][0] }) })
      runs.reload()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(null)
    }
  }

  const open = runs.data?.filter(r => r.status !== 'COMPLETED') || []
  const done = runs.data?.filter(r => r.status === 'COMPLETED') || []

  return (
    <Page icon={<RouteIcon size={22} />} title="My runs" intro="Runs on your truck, stop by stop, in driving order.">
      {runs.error && <ErrorBox message={runs.error} onRetry={runs.reload} />}
      {error && <div role="alert" className="notice is-bad" style={{ marginBottom: 14 }}>{error}</div>}
      {runs.loading && <div className="skeleton" style={{ height: 140 }} />}
      {runs.data && open.length === 0 && (
        <Card><p className="muted" style={{ margin: 0 }}>Nothing to drive right now. New runs show here once the dispatcher plans them.</p></Card>
      )}
      <div className="run-cards">
        {open.map(r => (
          <Card key={r.id}>
            <div style={{ display: 'flex', justifyContent: 'space-between', gap: 10, alignItems: 'baseline', flexWrap: 'wrap' }}>
              <h2 style={{ margin: 0 }}>{r.run_code}: {r.origin_id} to {r.destination}</h2>
              <span className={`pill ${runStatus[r.status][1]}`}>{runStatus[r.status][0]}</span>
            </div>
            <p className="small muted" style={{ margin: '6px 0 0' }}>Truck {r.truck_id}, {num(r.boxes)} boxes{r.cold ? ', keep refrigerated' : ''}, about {num(r.km)} km and {num(r.hours, 1)} hours.</p>
            <ol className="stop-list">
              {r.stops.map((s, i) => (
                <li key={i}>
                  <span className="stop-n">{i + 1}</span>
                  <span><strong>{s.customer_id}</strong>, {num(s.boxes)} boxes</span>
                  <span className="stop-meta">{s.arrival_h != null ? `about ${num(s.arrival_h, 1)} h in` : ''}</span>
                </li>
              ))}
            </ol>
            <div className="form-actions" style={{ marginTop: 14 }}>
              <button type="button" className="btn" disabled={busy === r.id} aria-busy={busy === r.id} onClick={() => advance(r)}>
                {busy === r.id && <Spinner />} {nextStep[r.status][1]}
              </button>
            </div>
          </Card>
        ))}
      </div>
      {done.length > 0 && <p className="small muted">{done.length} completed runs.</p>}
    </Page>
  )
}
