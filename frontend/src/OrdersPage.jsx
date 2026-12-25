import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { Plus, PackageSearch, Pencil, Save, Search } from 'lucide-react'
import { apiFetch, jsonBody, useApi, useAutoRefresh } from './api'
import { Page, Card, ErrorBox, Spinner, Notice } from './ui'
import { money, num, orderStatus, clock, dayTime, dayName, today } from './theme'
import ImportCard from './ImportCard'
import RepeatOrders from './RepeatOrders'
import { weekdays } from './weekdays'
import { can, useAuth } from './auth'

const emptyForm = { customer_id: '', sku_id: '', boxes: '', cold: false, max_lead_time_h: '48', deliver_on: '', repeat: [] }
const newId = () => `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`
// What was typed survives a lost session or a closed tab
const draftKey = (user) => `gl-order-draft-${user.id}`
const savedDraft = (user) => {
  try {
    return { ...emptyForm, ...JSON.parse(sessionStorage.getItem(draftKey(user))) }
  } catch {
    return emptyForm
  }
}
const EDITABLE = ['PENDING', 'CONFIRMED', 'UNSERVED', 'FAILED']

// Filter tabs: what a dispatcher usually looks for, in the order the work happens
const views = [
  ['open', 'Open', s => ['PENDING', 'CONFIRMED', 'PLANNED', 'DISPATCHED', 'UNSERVED', 'FAILED'].includes(s)],
  ['PENDING', 'Waiting to confirm', s => s === 'PENDING'],
  ['CONFIRMED', 'Confirmed', s => s === 'CONFIRMED'],
  ['moving', 'Planned or on the road', s => s === 'PLANNED' || s === 'DISPATCHED'],
  ['attention', 'Needs attention', s => s === 'UNSERVED' || s === 'FAILED'],
  ['done', 'Delivered or cancelled', s => s === 'DELIVERED' || s === 'CANCELLED'],
  ['all', 'All', () => true],
]

// One line under the status: where the boxes are, when they come, or why they didn't
function whereIs(o) {
  if (o.status === 'DELIVERED') return o.delivered_at ? dayTime(o.delivered_at) : ''
  if (o.status === 'FAILED' || o.status === 'UNSERVED') return o.note || ''
  const t = o.tracking
  if (!t) return ''
  if (t.eta) return new Date(t.eta) < new Date() ? 'Due any time now' : `Expected around ${new Date(t.eta).toDateString() === new Date().toDateString() ? clock(t.eta) : dayTime(t.eta)}`
  if (t.stage === 'TO_HUB') return 'On its way to the hub'
  if (t.stage === 'AT_HUB') return 'At the hub, leaving next'
  return t.truck_id ? `Truck ${t.truck_id}, not left yet` : 'Waiting for a truck'
}

function OrdersPage() {
  const { user } = useAuth()
  const buyer = user.role === 'buyer'
  const manager = can.manage(user)
  const catalog = useApi('/api/catalog')
  const orders = useApi('/api/orders')
  const repeats = useApi(can.order(user) ? '/api/repeat-orders' : null)
  const [form, setForm] = useState(() => savedDraft(user))
  const [requestId, setRequestId] = useState(newId) // stays the same until the order is in, so a retry can't add it twice
  const [status, setStatus] = useState(null) // { ok, text }
  const [editing, setEditing] = useState(null) // the order being changed
  const [sending, setSending] = useState(false)
  const [view, setView] = useState('open')
  const [query, setQuery] = useState('')
  const [rowBusy, setRowBusy] = useState(null)
  useAutoRefresh(() => { orders.refresh(); catalog.refresh() }) // prices change too

  useEffect(() => {
    if (!editing) sessionStorage.setItem(draftKey(user), JSON.stringify(form))
  }, [form, editing, user])

  const lists = catalog.data || catalog.previous
  const products = lists?.products || []
  const customers = lists?.customers || []
  const product = products.find(p => p.sku_id === form.sku_id)
  const mustBeCold = Boolean(Number(product?.cold_required))
  const set = (key) => (e) => setForm({ ...form, [key]: e.target.type === 'checkbox' ? e.target.checked : e.target.value })
  const list = useMemo(() => orders.data || orders.previous || [], [orders.data, orders.previous])

  const shown = useMemo(() => {
    const keep = views.find(v => v[0] === view)[2]
    const q = query.trim().toLowerCase()
    return [...list].sort((a, b) => b.id - a.id).filter(o => keep(o.status) && (!q || [o.customer_name, o.customer_id, o.sku_name, o.state, `order ${o.id}`]
      .some(x => String(x || '').toLowerCase().includes(q))))
  }, [list, view, query])
  const countFor = (key) => list.filter(o => views.find(v => v[0] === key)[2](o.status)).length

  const act = async (path, body, key) => {
    setRowBusy(key)
    setStatus(null)
    try {
      const res = await apiFetch(path, { method: body ? 'PATCH' : 'POST', headers: { 'Content-Type': 'application/json' }, body: body ? JSON.stringify(body) : undefined })
      if (res.message) setStatus({ ok: true, text: res.message })
      orders.refresh()
    } catch (err) {
      setStatus({ ok: false, text: err.message })
    } finally {
      setRowBusy(null)
    }
  }
  const orderAgain = (o) => {
    if (['UNSERVED', 'FAILED'].includes(o.status)
      && !window.confirm(`The dispatcher can still try to deliver these ${num(o.boxes)} boxes of ${o.sku_name}. Order more on top of them?`)) return
    fill(o, false)
  }
  const cancel = (o) => {
    if (window.confirm(`Cancel ${num(o.boxes)} boxes of ${o.sku_name} for ${o.customer_name}? It leaves every plan.`)) {
      act(`/api/orders/${o.id}`, { status: 'CANCELLED' }, o.id)
    }
  }
  const fill = (o, change) => {
    setEditing(change ? o : null)
    setForm({
      customer_id: o.customer_id, sku_id: o.sku_id, boxes: String(Math.round(o.boxes)), cold: Boolean(o.cold_storage_requested),
      max_lead_time_h: String(o.max_lead_time_h), deliver_on: (change && o.deliver_on) || '', repeat: [],
    })
    setStatus(null)
    const box = document.getElementById('o-boxes')
    box?.focus()
    box?.scrollIntoView({ block: 'center' })
  }
  const stopEditing = () => { setEditing(null); setForm(emptyForm) }
  const pendingCount = countFor('PENDING')

  const handleSubmit = async (e) => {
    e.preventDefault()
    setSending(true)
    setStatus(null)
    const deliver_on = form.deliver_on || null
    const boxes = Number(form.boxes)
    const price = product?.price_rm ?? null
    const total = price == null ? '' : `, ${money(boxes * price)}`
    try {
      if (editing) {
        await apiFetch(`/api/orders/${editing.id}/details`, jsonBody('PATCH', {
          boxes: boxes, cold: form.cold || mustBeCold, max_lead_time_h: parseFloat(form.max_lead_time_h), deliver_on,
        }))
        setStatus({ ok: true, text: `Order changed: ${form.boxes} boxes of ${editing.sku_name}${buyer ? '' : ` for ${editing.customer_name}`}${deliver_on ? `, for ${dayName(deliver_on)}` : ''}.` })
        stopEditing()
        orders.refresh()
        return
      }
      const forWho = buyer ? '' : ` for ${customers.find(c => c.customer_id === form.customer_id)?.customer_name || form.customer_id}`
      if (form.repeat.length) {
        const r = await apiFetch('/api/repeat-orders', jsonBody('POST', {
          request_id: requestId, expected_price_rm: price, customer_id: form.customer_id, sku_id: form.sku_id, boxes: boxes, cold: form.cold || mustBeCold,
          max_lead_time_h: parseFloat(form.max_lead_time_h), weekdays: form.repeat,
        }))
        setStatus({ ok: true, text: `${form.boxes} boxes of ${product?.sku_name || form.sku_id}${forWho} now ${form.repeat.length === 1 ? 'repeats' : 'repeat'} every ${form.repeat.length === 7 ? 'day' : form.repeat.map(d => weekdays[d]).join(', ')}. ${r.added_for.length ? `On the list now: ${r.added_for.map(dayName).join(', ')}.` : 'Each order joins the list 2 days ahead.'}` })
        setRequestId(newId())
        setForm({ ...emptyForm, customer_id: form.customer_id })
        orders.refresh()
        repeats.refresh()
        return
      }
      await apiFetch('/api/orders/new', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          request_id: requestId,
          expected_price_rm: price,
          customer_id: buyer ? user.customer_id : form.customer_id,
          sku_id: form.sku_id,
          boxes: boxes,
          cold: form.cold || mustBeCold,
          max_lead_time_h: parseFloat(form.max_lead_time_h),
          deliver_on,
        }),
      })
      setRequestId(newId())
      setStatus({ ok: true, text: `Order added${forWho}: ${num(boxes)} boxes of ${product?.sku_name || form.sku_id}${total}${deliver_on ? `, for ${dayName(deliver_on)}` : ''}.${manager ? ' Confirm it to put it on a truck plan.' : ' The dispatcher confirms it before it goes on a truck.'}` })
      setForm({ ...emptyForm, customer_id: form.customer_id })
      setView(buyer ? 'open' : 'PENDING')
      orders.refresh()
    } catch (err) {
      setStatus({ ok: false, text: err.offline ? `${err.message} If the order did get through, sending it again won't add a second one.` : err.message })
      orders.refresh()
      catalog.refresh()
    } finally {
      setSending(false)
    }
  }

  const myName = buyer ? (customers.find(c => c.customer_id === user.customer_id)?.customer_name || user.customer_id) : ''

  return (
    <Page icon={<PackageSearch size={22} />} title={buyer ? 'My orders' : 'Orders'}
      intro={buyer
        ? `Orders for ${myName}. New orders are confirmed by the dispatcher and go on the next delivery plan.`
        : 'Every order the planner is working with. New orders wait for you to confirm them; only confirmed orders go on a truck plan.'}>
      {catalog.error && <ErrorBox title="Products and customers didn't load" message={catalog.error} onRetry={catalog.reload} />}
      {can.order(user) && <Card title={editing ? 'Change an order' : 'Add an order'}>
        <form onSubmit={handleSubmit} className="form-grid">
          {!buyer && <div className="field">
            <label htmlFor="o-cust">Customer</label>
            <select id="o-cust" className="input" required disabled={Boolean(editing)} value={form.customer_id} onChange={set('customer_id')}>
              <option value="">Choose a customer</option>
              {customers.map(c => <option key={c.customer_id} value={c.customer_id}>{c.customer_name}{c.state ? `, ${c.state}` : ''}</option>)}
            </select>
            {manager && <span className="small muted">Not listed? <Link to="/customers">Add a customer</Link>.</span>}
          </div>}
          <div className="field">
            <label htmlFor="o-sku">Product</label>
            <select id="o-sku" className="input" required disabled={Boolean(editing)} value={form.sku_id} onChange={set('sku_id')}>
              <option value="">Choose a product</option>
              {products.map(p => <option key={p.sku_id} value={p.sku_id}>{p.sku_name || p.sku_id}</option>)}
            </select>
            {(editing || product)?.price_rm != null && <span className="small muted">{money((editing || product).price_rm)} a box{form.boxes > 0 && `, ${money(form.boxes * (editing || product).price_rm)} in all`}</span>}
          </div>
          <div className="field">
            <label htmlFor="o-boxes">Boxes</label>
            <input id="o-boxes" className="input" required type="number" min="1" max="100000" step="1" inputMode="numeric" placeholder="40" value={form.boxes} onChange={set('boxes')} />
          </div>
          <div className="field">
            <label htmlFor="o-day">Delivery day</label>
            <input id="o-day" className="input" type="date" disabled={form.repeat.length > 0} min={editing?.deliver_on && editing.deliver_on < today() ? editing.deliver_on : today()} value={form.deliver_on} onChange={set('deliver_on')} />
            <span className="small muted">{form.repeat.length ? 'Set by the repeat days.' : 'Leave empty for the next plan.'}</span>
          </div>
          <div className="field">
            <label htmlFor="o-lead">Deliver within (hours)</label>
            <input id="o-lead" className="input" required type="number" min="1" max="720" inputMode="numeric" value={form.max_lead_time_h} onChange={set('max_lead_time_h')} />
          </div>
          <div className="field">
            <span className="field-label">Cold chain</span>
            <label className="check">
              <input type="checkbox" checked={form.cold || mustBeCold} disabled={mustBeCold} onChange={set('cold')} /> Deliver refrigerated
            </label>
            {mustBeCold && <span className="small muted">{product.sku_name} always travels cold.</span>}
          </div>
          {!editing && <div className="field repeat-field" role="group" aria-labelledby="o-repeat">
            <span className="field-label" id="o-repeat">Repeat every week on</span>
            <div className="chips">
              {weekdays.map((name, d) => (
                <button key={d} type="button" className="chip" aria-pressed={form.repeat.includes(d)}
                  onClick={() => setForm({ ...form, deliver_on: '', repeat: form.repeat.includes(d) ? form.repeat.filter(x => x !== d) : [...form.repeat, d].sort() })}>{name}</button>
              ))}
            </div>
            <span className="small muted">Pick no day for a one-time order.</span>
          </div>}
          <div className="form-actions">
            <button type="submit" className="btn" disabled={sending} aria-busy={sending}>
              {sending ? <Spinner /> : editing ? <Save size={17} aria-hidden="true" /> : <Plus size={17} aria-hidden="true" />} {editing ? 'Save changes' : sending ? 'Adding order…' : form.repeat.length ? 'Add repeat order' : 'Add order'}
            </button>
            {editing && <button type="button" className="btn btn-quiet" onClick={stopEditing}>Cancel editing</button>}
          </div>
        </form>
      </Card>}
      <Notice status={status} style={{ marginBottom: 16 }} />

      {manager && pendingCount > 0 && (
        <div className="notice is-warn" style={{ marginBottom: 16, alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap' }}>
          <span>{pendingCount} {pendingCount === 1 ? 'order is' : 'orders are'} waiting to be confirmed. Only confirmed orders go on a truck plan.</span>
          <button type="button" className="btn" disabled={rowBusy === 'all'} aria-busy={rowBusy === 'all'} onClick={() => act('/api/orders/confirm-pending', null, 'all')}>
            {rowBusy === 'all' && <Spinner />} Confirm all {pendingCount}
          </button>
        </div>
      )}
      <Card flush title="Order lines" aside={`${shown.length} of ${list.length}`}>
        <div className="table-tools">
          <div className="chips" role="group" aria-label="Show orders">
            {views.map(([key, label]) => (
              <button key={key} type="button" className="chip" aria-pressed={view === key} onClick={() => setView(key)}>
                {label} <span className="chip-count">{countFor(key)}</span>
              </button>
            ))}
          </div>
          <label className="search">
            <Search size={16} aria-hidden="true" />
            <span className="sr-only">Search orders</span>
            <input type="search" className="input" placeholder={buyer ? 'Search products' : 'Search customer, product or region'} value={query} onChange={e => setQuery(e.target.value)} />
          </label>
        </div>
        {orders.error && !orders.previous ? <div style={{ padding: '0 22px 22px' }}><ErrorBox message={orders.error} onRetry={orders.reload} /></div> : (
          <div className="table-wrap" style={{ maxHeight: 560 }}>
            {orders.error && <p role="status" className="small is-bad-text" style={{ margin: '0 22px 10px' }}>This list may be out of date. {orders.error}</p>}
            <table className="table table-cards">
              <thead>
                <tr>{!buyer && <th>Customer</th>}<th>Product</th><th className="num">Boxes</th><th>Cold chain</th><th>Delivery day</th><th className="num">Deliver within</th><th>Added</th><th>Status</th><th><span className="sr-only">Actions</span></th></tr>
              </thead>
              <tbody>
                {!orders.data && !orders.previous && [0, 1, 2, 3].map(i => (
                  <tr key={i}><td colSpan={9}><div className="skeleton" style={{ height: 18 }} /></td></tr>
                ))}
                {(orders.data || orders.previous) && shown.length === 0 && (
                  <tr><td colSpan={9} className="muted" style={{ padding: 22 }}>
                    {list.length === 0 ? (buyer ? 'No orders yet. Add your first one above.' : 'No orders yet. Add one above or upload a workbook.') : 'No orders match. Try another tab or clear the search.'}
                  </td></tr>
                )}
                {shown.map(o => (
                  <tr key={o.id}>
                    {!buyer && <td><strong>{o.customer_name}</strong><div className="small muted">{o.state}</div></td>}
                    <td>{o.sku_name}<div className="small muted">Order {o.id}</div></td>
                    <td className="num" data-label="Boxes">{num(o.boxes)}{buyer && o.price_rm != null && <div className="small muted">{money(o.boxes * o.price_rm)}</div>}</td>
                    <td data-label="Cold chain">{o.cold_storage_requested ? <span className="pill is-cold">Refrigerated</span> : <span className="muted">No</span>}</td>
                    <td data-label="Delivery day">{o.deliver_on
                      ? <span className={o.deliver_on < today() && EDITABLE.includes(o.status) ? 'is-bad-text' : ''}>{o.deliver_on < today() && EDITABLE.includes(o.status) ? 'Overdue, ' : ''}{dayName(o.deliver_on)}</span>
                      : <span className="muted">{['PENDING', 'CONFIRMED'].includes(o.status) ? 'Next plan' : '-'}</span>}</td>
                    <td className="num" data-label="Deliver within">{o.max_lead_time_h} h</td>
                    <td data-label="Added">{o.source === 'manual' ? <span className="pill is-ok">In the app</span> : o.source === 'repeat' ? <span className="pill is-cold">Repeat</span> : <span className="muted">Workbook</span>}</td>
                    <td data-label="Status" className="card-first"><span className={`pill ${orderStatus[o.status]?.[1] || 'is-amb'}`}>{orderStatus[o.status]?.[0] || o.status}</span>{whereIs(o) && <div className="small muted order-where">{whereIs(o)}</div>}{o.split_from && <div className="small muted order-where">Part of order {o.split_from}</div>}</td>
                    <td className="row-actions">
                      {manager && ['PENDING', 'UNSERVED', 'FAILED', 'CANCELLED'].includes(o.status) && (
                        <button type="button" className="btn btn-quiet btn-sm" disabled={rowBusy === o.id} onClick={() => act(`/api/orders/${o.id}`, { status: 'CONFIRMED' }, o.id)}>
                          {o.status === 'CANCELLED' ? 'Reopen' : o.status === 'FAILED' ? 'Try again' : 'Confirm'}
                        </button>
                      )}
                      {((manager && EDITABLE.includes(o.status)) || (buyer && o.status === 'PENDING')) && (
                        <button type="button" className="btn btn-quiet btn-sm" disabled={rowBusy === o.id} onClick={() => fill(o, true)}><Pencil size={14} aria-hidden="true" /> Change</button>
                      )}
                      {((manager && ['PENDING', 'CONFIRMED', 'UNSERVED', 'FAILED', 'PLANNED'].includes(o.status)) || (buyer && o.status === 'PENDING')) && (
                        <button type="button" className="btn btn-quiet btn-sm" disabled={rowBusy === o.id} onClick={() => cancel(o)}>Cancel</button>
                      )}
                      {buyer && o.status !== 'PENDING' && <button type="button" className="btn btn-quiet btn-sm" onClick={() => orderAgain(o)}>Order again</button>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      {can.order(user) && <RepeatOrders list={repeats.data || repeats.previous || []} buyer={buyer} onStart={() => setStatus(null)} onChange={() => { repeats.refresh(); orders.refresh() }} />}
      {manager && <ImportCard onImported={() => { catalog.reload(); orders.reload() }} />}
    </Page>
  )
}

export default OrdersPage
