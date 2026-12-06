import { useState } from 'react'
import { Plus, PackageSearch } from 'lucide-react'
import { apiFetch, useApi } from './api'
import { Page, Card, ErrorBox, Spinner } from './ui'
import { orderStatus } from './theme'
import ImportCard from './ImportCard'
import { can, useAuth } from './auth'

const emptyForm = { customer_id: '', sku_id: '', boxes: '', cold: false, max_lead_time_h: '48', lat: '', lon: '', state: '' }

function OrdersPage() {
  const { user } = useAuth()
  const buyer = user.role === 'buyer'
  const catalog = useApi('/api/catalog')
  const orders = useApi('/api/orders')
  const [form, setForm] = useState(emptyForm)
  const [status, setStatus] = useState(null) // { ok, text }
  const [sending, setSending] = useState(false)

  const products = catalog.data?.products || []
  const customers = catalog.data?.customers || []
  const regions = catalog.data?.regions || []
  const productName = Object.fromEntries(products.map(p => [p.sku_id, p.sku_name || p.sku_id]))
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

  const [rowBusy, setRowBusy] = useState(null)
  const act = async (path, body, key) => {
    setRowBusy(key)
    setStatus(null)
    try {
      const res = await apiFetch(path, { method: body ? 'PATCH' : 'POST', headers: { 'Content-Type': 'application/json' }, body: body ? JSON.stringify(body) : undefined })
      if (res.message) setStatus({ ok: true, text: res.message })
      orders.reload()
    } catch (err) {
      setStatus({ ok: false, text: err.message })
    } finally {
      setRowBusy(null)
    }
  }
  const pendingCount = orders.data?.filter(o => o.status === 'PENDING').length || 0

  const handleSubmit = async (e) => {
    e.preventDefault()
    setSending(true)
    setStatus(null)
    try {
      const data = await apiFetch('/api/orders/new', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          customer_id: buyer ? user.customer_id : form.customer_id.trim(),
          sku_id: form.sku_id,
          boxes: parseInt(form.boxes, 10),
          cold: form.cold,
          max_lead_time_h: parseFloat(form.max_lead_time_h),
          lat: buyer ? 0 : parseFloat(form.lat),
          lon: buyer ? 0 : parseFloat(form.lon),
          state: form.state,
        }),
      })
      setStatus({ ok: true, text: buyer ? 'Order saved. It goes into the next delivery plan.' : `Order saved for ${form.customer_id.toUpperCase()}. Plans now include it (${data.order_lines} order lines).` })
      setForm(emptyForm)
      orders.reload()
    } catch (err) {
      setStatus({ ok: false, text: err.message })
    } finally {
      setSending(false)
    }
  }

  return (
    <Page icon={<PackageSearch size={22} />} title={buyer ? 'My orders' : 'Orders'}
      intro={buyer
        ? `Orders for ${user.customer_id}. A new order goes into the next delivery plan.`
        : 'Every order line the planner is working with. A new order goes into the dispatch plan and the what-if results straight away.'}>
      {catalog.error && <ErrorBox title="Products and customers didn't load" message={catalog.error} onRetry={catalog.reload} />}
      {can.manage(user) && <ImportCard onImported={() => { catalog.reload(); orders.reload() }} />}
      {can.order(user) && <Card title="Add an order">
        <form onSubmit={handleSubmit} className="form-grid">
          {!buyer && <div className="field">
            <label htmlFor="o-cust">Customer</label>
            <input id="o-cust" className="input" required list="known-customers" placeholder="C001 or a new ID" value={form.customer_id} onChange={pickCustomer} />
            <datalist id="known-customers">
              {customers.map(c => <option key={c.customer_id} value={c.customer_id}>{c.state}</option>)}
            </datalist>
          </div>}
          <div className="field">
            <label htmlFor="o-sku">Product</label>
            <select id="o-sku" className="input" required value={form.sku_id} onChange={pickProduct}>
              <option value="">Choose a product</option>
              {products.map(p => <option key={p.sku_id} value={p.sku_id}>{p.sku_name || p.sku_id}</option>)}
            </select>
          </div>
          <div className="field">
            <label htmlFor="o-boxes">Boxes</label>
            <input id="o-boxes" className="input" required type="number" min="1" inputMode="numeric" placeholder="40" value={form.boxes} onChange={set('boxes')} />
          </div>
          <div className="field">
            <label htmlFor="o-lead">Deliver within (hours)</label>
            <input id="o-lead" className="input" required type="number" min="1" inputMode="numeric" value={form.max_lead_time_h} onChange={set('max_lead_time_h')} />
          </div>
          {!buyer && <>
          <div className="field">
            <label htmlFor="o-lat">Latitude</label>
            <input id="o-lat" className="input" required type="number" step="any" inputMode="decimal" value={form.lat} onChange={set('lat')} />
          </div>
          <div className="field">
            <label htmlFor="o-lon">Longitude</label>
            <input id="o-lon" className="input" required type="number" step="any" inputMode="decimal" value={form.lon} onChange={set('lon')} />
          </div>
          <div className="field">
            <label htmlFor="o-state">Region</label>
            <input id="o-state" className="input" list="known-regions" value={form.state} onChange={set('state')} />
            <datalist id="known-regions">{regions.map(r => <option key={r} value={r} />)}</datalist>
          </div>
          </>}
          <div className="field">
            <span className="field-label">Cold chain</span>
            <label className="check"><input type="checkbox" checked={form.cold} onChange={set('cold')} /> Keep refrigerated</label>
          </div>
          <div className="form-actions">
            <button type="submit" className="btn" disabled={sending} aria-busy={sending}>
              {sending ? <Spinner /> : <Plus size={17} aria-hidden="true" />} {sending ? 'Adding order…' : 'Add order'}
            </button>
            {status && <div role="status" className={`notice ${status.ok ? 'is-ok' : 'is-bad'}`}>{status.text}</div>}
          </div>
        </form>
      </Card>}

      {can.manage(user) && pendingCount > 0 && (
        <div className="notice is-warn" style={{ marginBottom: 16, alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap' }}>
          <span>{pendingCount} orders are waiting to be confirmed. Only confirmed orders go on today's truck plan.</span>
          <button type="button" className="btn" disabled={rowBusy === 'all'} aria-busy={rowBusy === 'all'} onClick={() => act('/api/orders/confirm-pending', null, 'all')}>
            {rowBusy === 'all' && <Spinner />} Confirm all
          </button>
        </div>
      )}
      <Card flush title="Order lines" aside={orders.data ? `${orders.data.length} lines` : null}>
        {orders.error ? <div style={{ padding: '0 22px 22px' }}><ErrorBox message={orders.error} onRetry={orders.reload} /></div> : (
          <div className="table-wrap" style={{ maxHeight: 560 }}>
            <table className="table">
              <thead>
                <tr><th>Customer</th><th>Region</th><th>Product</th><th className="num">Boxes</th><th>Cold chain</th><th className="num">Deliver within</th><th>Added</th><th>Status</th><th><span className="sr-only">Actions</span></th></tr>
              </thead>
              <tbody>
                {orders.loading && [0, 1, 2, 3].map(i => (
                  <tr key={i}><td colSpan={9}><div className="skeleton" style={{ height: 18 }} /></td></tr>
                ))}
                {orders.data?.map(o => (
                  <tr key={o.id}>
                    <td><strong>{o.customer_id}</strong></td>
                    <td>{o.state}</td>
                    <td>{productName[o.sku_id] || o.sku_id}</td>
                    <td className="num">{o.boxes}</td>
                    <td>{o.cold_storage_requested ? <span className="pill is-cold">Requested</span> : <span className="muted">No</span>}</td>
                    <td className="num">{o.max_lead_time_h} h</td>
                    <td>{o.source === 'manual' ? <span className="pill is-ok">In the app</span> : <span className="muted">Workbook</span>}</td>
                    <td><span className={`pill ${orderStatus[o.status]?.[1] || 'is-amb'}`}>{orderStatus[o.status]?.[0] || o.status}</span></td>
                    <td className="row-actions">
                      {can.manage(user) && ['PENDING', 'UNSERVED'].includes(o.status) && (
                        <button type="button" className="btn btn-quiet btn-sm" disabled={rowBusy === o.id} onClick={() => act(`/api/orders/${o.id}`, { status: 'CONFIRMED' }, o.id)}>Confirm</button>
                      )}
                      {((can.manage(user) && ['PENDING', 'CONFIRMED', 'UNSERVED', 'PLANNED'].includes(o.status)) || (buyer && o.status === 'PENDING')) && (
                        <button type="button" className="btn btn-quiet btn-sm" disabled={rowBusy === o.id} onClick={() => act(`/api/orders/${o.id}`, { status: 'CANCELLED' }, o.id)}>Cancel</button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </Page>
  )
}

export default OrdersPage
