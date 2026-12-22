import { useMemo, useState } from 'react'
import { MapContainer, TileLayer, CircleMarker, Tooltip, useMapEvents } from 'react-leaflet'
import 'leaflet/dist/leaflet.css'
import { Store, Plus, Search, Pencil } from 'lucide-react'
import { apiFetch, useApi } from './api'
import { Page, Card, ErrorBox, Spinner } from './ui'
import { mapColors } from './theme'

const empty = { customer_name: '', state: '', lat: '', lon: '' }

function ClickToPlace({ onPick }) {
  useMapEvents({ click: (e) => onPick(e.latlng) })
  return null
}

// Customers: the shops and markets the co-op delivers to. Orders pick from this list.
export default function CustomersPage() {
  const customers = useApi('/api/customers')
  const catalog = useApi('/api/catalog')
  const [form, setForm] = useState(empty)
  const [editing, setEditing] = useState(null) // customer_id being edited
  const [busy, setBusy] = useState(false)
  const [status, setStatus] = useState(null)
  const [query, setQuery] = useState('')

  const list = useMemo(() => customers.data || customers.previous || [], [customers.data, customers.previous])
  const regions = catalog.data?.regions || []
  const q = query.trim().toLowerCase()
  const shown = list.filter(c => !q || [c.customer_name, c.customer_id, c.state].some(x => String(x || '').toLowerCase().includes(q)))
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value })
  const hasPoint = form.lat !== '' && form.lon !== ''

  const startEdit = (c) => {
    setEditing(c.customer_id)
    setForm({ customer_name: c.customer_name, state: c.state || '', lat: String(c.lat), lon: String(c.lon) })
    setStatus(null)
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }
  const stopEdit = () => { setEditing(null); setForm(empty) }

  const save = async (e) => {
    e.preventDefault()
    setBusy(true)
    setStatus(null)
    try {
      const body = JSON.stringify({ customer_name: form.customer_name, state: form.state, lat: parseFloat(form.lat), lon: parseFloat(form.lon) })
      const headers = { 'Content-Type': 'application/json' }
      const c = editing
        ? await apiFetch(`/api/customers/${editing}`, { method: 'PATCH', headers, body })
        : await apiFetch('/api/customers', { method: 'POST', headers, body })
      setStatus({ ok: true, text: editing ? `Saved ${c.customer_name}.` : `Added ${c.customer_name} as ${c.customer_id}. You can now take orders for them.` })
      stopEdit()
      customers.refresh()
    } catch (err) {
      setStatus({ ok: false, text: err.message })
    } finally {
      setBusy(false)
    }
  }

  return (
    <Page icon={<Store size={22} />} title="Customers"
      intro="The shops and markets you deliver to. Orders are taken for customers on this list, and the planner routes trucks to the spot you set here.">
      <Card title={editing ? `Edit ${editing}` : 'Add a customer'}>
        <form className="customer-form" onSubmit={save}>
          <div className="form-grid">
            <div className="field">
              <label htmlFor="c-name">Name</label>
              <input id="c-name" className="input" required maxLength={120} placeholder="Bentong Fresh Market" value={form.customer_name} onChange={set('customer_name')} />
            </div>
            <div className="field">
              <label htmlFor="c-state">State</label>
              <input id="c-state" className="input" list="c-regions" maxLength={60} placeholder="Pahang" value={form.state} onChange={set('state')} />
              <datalist id="c-regions">{regions.map(r => <option key={r} value={r} />)}</datalist>
            </div>
            <div className="field">
              <label htmlFor="c-lat">Latitude</label>
              <input id="c-lat" className="input" required type="number" step="any" min="-90" max="90" inputMode="decimal" value={form.lat} onChange={set('lat')} />
            </div>
            <div className="field">
              <label htmlFor="c-lon">Longitude</label>
              <input id="c-lon" className="input" required type="number" step="any" min="-180" max="180" inputMode="decimal" value={form.lon} onChange={set('lon')} />
            </div>
          </div>
          <div className="pick-map">
            <MapContainer center={hasPoint ? [Number(form.lat), Number(form.lon)] : [3.6, 102]} zoom={hasPoint ? 10 : 6} scrollWheelZoom={false}>
              <TileLayer
                attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> &copy; <a href="https://carto.com/attributions">CARTO</a>'
                url="https://{s}.basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}{r}.png"
              />
              <ClickToPlace onPick={({ lat, lng }) => setForm(f => ({ ...f, lat: lat.toFixed(5), lon: lng.toFixed(5) }))} />
              {list.filter(c => c.customer_id !== editing).map(c => (
                <CircleMarker key={c.customer_id} center={[c.lat, c.lon]} radius={5}
                  pathOptions={{ color: '#fff', weight: 1.5, fillColor: mapColors.customer, fillOpacity: 0.8 }}>
                  <Tooltip>{c.customer_name}</Tooltip>
                </CircleMarker>
              ))}
              {hasPoint && (
                <CircleMarker center={[Number(form.lat), Number(form.lon)]} radius={9}
                  pathOptions={{ color: '#fff', weight: 2, fillColor: mapColors.late, fillOpacity: 1 }}>
                  <Tooltip permanent direction="top">{form.customer_name || 'New customer'}</Tooltip>
                </CircleMarker>
              )}
            </MapContainer>
            <p className="small muted">Click the map to drop the delivery point, or type the coordinates from Google Maps (right-click a place there to copy them).</p>
          </div>
          <div className="form-actions">
            <button type="submit" className="btn" disabled={busy} aria-busy={busy}>
              {busy ? <Spinner /> : <Plus size={17} aria-hidden="true" />} {editing ? 'Save changes' : 'Add customer'}
            </button>
            {editing && <button type="button" className="btn btn-quiet" onClick={stopEdit}>Cancel editing</button>}
          </div>
        </form>
      </Card>
      {status && <div role="status" className={`notice ${status.ok ? 'is-ok' : 'is-bad'}`} style={{ marginBottom: 16 }}>{status.text}</div>}

      <Card flush title="All customers" aside={`${shown.length} of ${list.length}`}>
        <div className="table-tools">
          <label className="search">
            <Search size={16} aria-hidden="true" />
            <span className="sr-only">Search customers</span>
            <input type="search" className="input" placeholder="Search name, ID or state" value={query} onChange={e => setQuery(e.target.value)} />
          </label>
        </div>
        {customers.error ? <div style={{ padding: '0 22px 22px' }}><ErrorBox message={customers.error} onRetry={customers.reload} /></div> : (
          <div className="table-wrap" style={{ maxHeight: 520 }}>
            <table className="table">
              <thead><tr><th>Name</th><th>ID</th><th>State</th><th className="num">Open orders</th><th>Location</th><th><span className="sr-only">Actions</span></th></tr></thead>
              <tbody>
                {!customers.data && !customers.previous && <tr><td colSpan={6}><div className="skeleton" style={{ height: 18 }} /></td></tr>}
                {shown.map(c => (
                  <tr key={c.customer_id}>
                    <td><strong>{c.customer_name}</strong></td>
                    <td className="muted">{c.customer_id}</td>
                    <td>{c.state}</td>
                    <td className="num">{c.open_orders}</td>
                    <td><a href={`https://www.google.com/maps?q=${c.lat},${c.lon}`} target="_blank" rel="noreferrer">{c.lat.toFixed(3)}, {c.lon.toFixed(3)}</a></td>
                    <td className="row-actions">
                      <button type="button" className="btn btn-quiet btn-sm" onClick={() => startEdit(c)}><Pencil size={14} aria-hidden="true" /> Edit</button>
                    </td>
                  </tr>
                ))}
                {(customers.data || customers.previous) && shown.length === 0 && (
                  <tr><td colSpan={6} className="muted" style={{ padding: 22 }}>No customers match.</td></tr>
                )}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </Page>
  )
}
