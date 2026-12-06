import { useState } from 'react'
import { Send, PackageSearch } from 'lucide-react'
import { apiFetch, useApi } from './api'
import { Page, Card, ErrorBox } from './ui'
import { inputStyle, labelStyle, buttonStyle, colors, th, td } from './theme'

const emptyForm = { customer_id: '', sku_id: '', boxes: '', cold: false, max_lead_time_h: '48', lat: '', lon: '', state: '' }

function OrdersPage() {
  const catalog = useApi('/api/catalog')
  const orders = useApi('/api/orders')
  const [form, setForm] = useState(emptyForm)
  const [status, setStatus] = useState(null) // { ok, text }
  const [sending, setSending] = useState(false)

  const products = catalog.data?.products || []
  const customers = catalog.data?.customers || []
  const regions = catalog.data?.regions || []
  const set = (key) => (e) => setForm({ ...form, [key]: e.target.type === 'checkbox' ? e.target.checked : e.target.value })

  // Picking a known customer fills in their location.
  const pickCustomer = (e) => {
    const id = e.target.value.toUpperCase()
    const known = customers.find(c => c.customer_id === id)
    setForm(known
      ? { ...form, customer_id: id, lat: String(known.lat), lon: String(known.lon), state: known.state }
      : { ...form, customer_id: e.target.value })
  }

  const pickProduct = (e) => {
    const p = products.find(x => x.sku_id === e.target.value)
    setForm({ ...form, sku_id: e.target.value, cold: p ? Boolean(Number(p.cold_required)) || form.cold : form.cold })
  }

  const handleSubmit = async (e) => {
    e.preventDefault()
    setSending(true)
    setStatus(null)
    try {
      const data = await apiFetch('/api/orders/new', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          customer_id: form.customer_id.trim(),
          sku_id: form.sku_id,
          boxes: parseInt(form.boxes, 10),
          cold: form.cold,
          max_lead_time_h: parseFloat(form.max_lead_time_h),
          lat: parseFloat(form.lat),
          lon: parseFloat(form.lon),
          state: form.state,
        }),
      })
      setStatus({ ok: true, text: `${data.message} ${data.order_lines} order lines in total.` })
      setForm(emptyForm)
      orders.reload()
    } catch (err) {
      setStatus({ ok: false, text: err.message })
    } finally {
      setSending(false)
    }
  }

  return (
    <Page wide icon={<PackageSearch />} title="Orders"
      intro="Every order line the planner is working with. Add a new order and the dispatch plan and simulations include it straight away.">
      {catalog.error && <ErrorBox message={catalog.error} onRetry={catalog.reload} />}
      <Card>
        <h3 style={{ marginTop: 0 }}>New order</h3>
        <form onSubmit={handleSubmit} style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(180px, 1fr))', gap: '15px' }}>
          <div>
            <label htmlFor="o-cust" style={labelStyle}>Customer</label>
            <input id="o-cust" required list="known-customers" placeholder="C001 or a new ID" value={form.customer_id} onChange={pickCustomer} style={inputStyle} />
            <datalist id="known-customers">
              {customers.map(c => <option key={c.customer_id} value={c.customer_id}>{c.state}</option>)}
            </datalist>
          </div>
          <div>
            <label htmlFor="o-sku" style={labelStyle}>Product</label>
            <select id="o-sku" required value={form.sku_id} onChange={pickProduct} style={inputStyle}>
              <option value="">Choose…</option>
              {products.map(p => <option key={p.sku_id} value={p.sku_id}>{p.sku_name || p.sku_id}</option>)}
            </select>
          </div>
          <div>
            <label htmlFor="o-boxes" style={labelStyle}>Boxes</label>
            <input id="o-boxes" required type="number" min="1" placeholder="e.g. 40" value={form.boxes} onChange={set('boxes')} style={inputStyle} />
          </div>
          <div>
            <label htmlFor="o-lead" style={labelStyle}>Deliver within (hours)</label>
            <input id="o-lead" required type="number" min="1" value={form.max_lead_time_h} onChange={set('max_lead_time_h')} style={inputStyle} />
          </div>
          <div>
            <label htmlFor="o-lat" style={labelStyle}>Latitude</label>
            <input id="o-lat" required type="number" step="any" value={form.lat} onChange={set('lat')} style={inputStyle} />
          </div>
          <div>
            <label htmlFor="o-lon" style={labelStyle}>Longitude</label>
            <input id="o-lon" required type="number" step="any" value={form.lon} onChange={set('lon')} style={inputStyle} />
          </div>
          <div>
            <label htmlFor="o-state" style={labelStyle}>Region</label>
            <input id="o-state" list="known-regions" value={form.state} onChange={set('state')} style={inputStyle} />
            <datalist id="known-regions">{regions.map(r => <option key={r} value={r} />)}</datalist>
          </div>
          <label style={{ ...labelStyle, display: 'flex', alignItems: 'center', gap: '8px', marginTop: '28px' }}>
            <input type="checkbox" checked={form.cold} onChange={set('cold')} /> Needs cold chain
          </label>
          <div style={{ gridColumn: '1 / -1' }}>
            <button type="submit" disabled={sending} style={{ ...buttonStyle(!sending), display: 'flex', gap: '8px', alignItems: 'center', padding: '12px 20px' }}>
              <Send size={16} /> {sending ? 'Adding…' : 'Add order'}
            </button>
            {status && <div role="status" style={{ marginTop: '10px', color: status.ok ? colors.green : colors.red }}>{status.text}</div>}
          </div>
        </form>
      </Card>

      <Card style={{ padding: 0, overflowX: 'auto' }}>
        {orders.error ? <div style={{ padding: '15px' }}><ErrorBox message={orders.error} onRetry={orders.reload} /></div> : (
          <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: '13px' }}>
            <thead>
              <tr>{['Customer', 'Region', 'Product', 'Boxes', 'Cold chain', 'Deliver within'].map(h => <th key={h} style={th}>{h}</th>)}</tr>
            </thead>
            <tbody>
              {orders.loading && <tr><td style={td} colSpan={6}>Loading orders…</td></tr>}
              {orders.data?.map((o, i) => (
                <tr key={i}>
                  <td style={td}>{o.customer_id}</td>
                  <td style={td}>{o.state}</td>
                  <td style={td}>{o.sku_id}</td>
                  <td style={td}>{o.boxes}</td>
                  <td style={td}>{o.cold_storage_requested ? 'Yes' : 'No'}</td>
                  <td style={td}>{o.max_lead_time_h} h</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </Page>
  )
}

export default OrdersPage
