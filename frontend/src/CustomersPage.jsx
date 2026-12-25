import { useMemo, useState } from 'react'
import { Store, Plus, Search, Pencil, Trash2 } from 'lucide-react'
import { apiFetch, useApi } from './api'
import { Page, Card, ErrorBox, Spinner, Notice } from './ui'
import { tel } from './phone'
import PlacePicker from './PlacePicker'

const empty = { customer_name: '', state: '', phone: '', lat: '', lon: '' }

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

  const startEdit = (c) => {
    setEditing(c.customer_id)
    setForm({ customer_name: c.customer_name, state: c.state || '', phone: c.phone || '', lat: String(c.lat), lon: String(c.lon) })
    setStatus(null)
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }
  const stopEdit = () => { setEditing(null); setForm(empty) }

  const save = async (e) => {
    e.preventDefault()
    setBusy(true)
    setStatus(null)
    try {
      const body = JSON.stringify({ customer_name: form.customer_name, state: form.state, phone: form.phone, lat: parseFloat(form.lat), lon: parseFloat(form.lon) })
      const headers = { 'Content-Type': 'application/json' }
      const c = editing
        ? await apiFetch(`/api/customers/${encodeURIComponent(editing)}`, { method: 'PATCH', headers, body })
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

  const remove = async (c) => {
    if (!window.confirm(`Remove ${c.customer_name}? This can't be undone.`)) return
    try {
      setStatus({ ok: true, text: (await apiFetch(`/api/customers/${encodeURIComponent(c.customer_id)}`, { method: 'DELETE' })).message })
      if (editing === c.customer_id) stopEdit()
      customers.refresh()
    } catch (err) {
      setStatus({ ok: false, text: err.message })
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
              <label htmlFor="c-phone">Phone (optional)</label>
              <input id="c-phone" className="input" type="tel" maxLength={20} pattern="\+?[0-9][0-9 \(\)\-]{5,18}" title="A phone number, such as 012-345 6789" placeholder="012-345 6789" value={form.phone} onChange={set('phone')} />
              <span className="small muted">Drivers can call or WhatsApp it.</span>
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
          <PlacePicker key={editing || 'new'} lat={form.lat} lon={form.lon} name={form.customer_name || 'New customer'}
            others={list.filter(c => c.customer_id !== editing).map(c => ({ id: c.customer_id, name: c.customer_name, lat: c.lat, lon: c.lon }))}
            onPick={p => setForm(f => ({ ...f, ...p }))} />
          <div className="form-actions">
            <button type="submit" className="btn" disabled={busy} aria-busy={busy}>
              {busy ? <Spinner /> : <Plus size={17} aria-hidden="true" />} {editing ? 'Save changes' : 'Add customer'}
            </button>
            {editing && <button type="button" className="btn btn-quiet" onClick={stopEdit}>Cancel editing</button>}
          </div>
        </form>
      </Card>
      <Notice status={status} style={{ marginBottom: 16 }} />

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
            <table className="table table-cards">
              <thead><tr><th>Name</th><th>ID</th><th>State</th><th>Phone</th><th className="num">Open orders</th><th>Location</th><th><span className="sr-only">Actions</span></th></tr></thead>
              <tbody>
                {!customers.data && !customers.previous && <tr><td colSpan={7}><div className="skeleton" style={{ height: 18 }} /></td></tr>}
                {shown.map(c => (
                  <tr key={c.customer_id}>
                    <td><strong>{c.customer_name}</strong></td>
                    <td className="muted" data-label="ID">{c.customer_id}</td>
                    <td data-label="State">{c.state}</td>
                    <td data-label="Phone">{c.phone ? <a href={tel(c.phone)}>{c.phone}</a> : <span className="muted">-</span>}</td>
                    <td className="num" data-label="Open orders">{c.open_orders}</td>
                    <td data-label="Location"><a href={`https://www.google.com/maps?q=${c.lat},${c.lon}`} target="_blank" rel="noreferrer">{c.lat.toFixed(3)}, {c.lon.toFixed(3)}</a></td>
                    <td className="row-actions">
                      <button type="button" className="btn btn-quiet btn-sm" onClick={() => startEdit(c)}><Pencil size={14} aria-hidden="true" /> Edit</button>
                      <button type="button" className="btn btn-quiet btn-sm" onClick={() => remove(c)}><Trash2 size={14} aria-hidden="true" /> Remove<span className="sr-only"> {c.customer_name}</span></button>
                    </td>
                  </tr>
                ))}
                {(customers.data || customers.previous) && shown.length === 0 && (
                  <tr><td colSpan={7} className="muted" style={{ padding: 22 }}>No customers match.</td></tr>
                )}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </Page>
  )
}
