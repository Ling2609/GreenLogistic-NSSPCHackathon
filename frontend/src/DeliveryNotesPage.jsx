import { Link, useParams } from 'react-router-dom'
import { ArrowLeft, FileText, Printer } from 'lucide-react'
import { useApi } from './api'
import { Page, Card, ErrorBox } from './ui'
import { num } from './theme'

const day = (iso) => new Date(`${iso}T00:00:00Z`).toLocaleDateString('en-MY', { weekday: 'short', day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' })

// One page for every stop on a plan. The driver leaves it with the boxes and brings back a signed copy.
export default function DeliveryNotesPage() {
  const { plan: id } = useParams()
  const plan = useApi(`/api/dispatch/${encodeURIComponent(id)}`)
  const settings = useApi('/api/settings')
  const error = plan.error || settings.error
  const notes = (plan.data?.runs || []).filter(r => r.leg !== 'linehaul').flatMap(r => r.stops.map((s, i) => ({ r, s, no: `${id}-${r.run_code}-${i + 1}` })))
  const b = settings.data
  return (
    <Page icon={<FileText size={22} />} title={`Delivery notes for plan ${id}`} intro="One page for each stop, for the shop to sign.">
      <div className="report-actions no-print" style={{ marginBottom: 16 }}>
        <button type="button" className="btn" disabled={!notes.length || !b} onClick={() => window.print()}><Printer size={17} aria-hidden="true" /> Print {notes.length} {notes.length === 1 ? 'page' : 'pages'}</button>
        <Link className="btn btn-quiet" to="/"><ArrowLeft size={17} aria-hidden="true" /> Today&apos;s dispatch</Link>
      </div>
      {error && <ErrorBox message={error} onRetry={() => { plan.reload(); settings.reload() }} />}
      {b && !b.business_name && <p className="muted no-print">Add your co-op&apos;s name and address on <Link to="/setup">Setup</Link> to print them here.</p>}
      {!error && !(plan.data && b) && <div className="skeleton" style={{ height: 260 }} />}
      {b && notes.map(({ r, s, no }) => (
        <Card key={no} className="paper note">
          <div className="paper-head">
            <div>
              <h2>Delivery note {no}</h2>
              <p><strong>{s.name}</strong><br /><span className="muted">{plan.data.for_day && day(plan.data.for_day)}</span></p>
            </div>
            <div className="paper-from">
              <strong>{b.business_name || 'GreenLogistics'}</strong>
              {b.business_details && <p>{b.business_details}</p>}
            </div>
          </div>
          <p className="small muted">From {r.origin_name}, run {r.run_code}{r.truck_id ? `, truck ${r.truck_id}` : ''}{r.cold ? ', keep cold' : ''}</p>
          <table className="table">
            <thead><tr><th>Product</th><th className="num">Boxes</th><th className="num">Boxes sent back</th></tr></thead>
            <tbody>
              {s.lines.map((ln, i) => <tr key={i}><td><strong>{ln.name}</strong></td><td className="num">{num(ln.boxes)}</td><td className="num">{s.returned?.find(x => x.sku_id === ln.sku_id)?.boxes ?? ''}</td></tr>)}
            </tbody>
          </table>
          <p className="paper-total"><span>Total</span> <strong>{num(s.boxes)} boxes</strong></p>
          <div className="paper-sign"><span>Received by (name and stamp)</span><span>Signature</span><span>Time</span></div>
        </Card>
      ))}
    </Page>
  )
}
