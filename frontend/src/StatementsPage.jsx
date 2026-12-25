import { useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { ArrowLeft, Download, MessageCircle, Pencil, Printer, ReceiptText } from 'lucide-react'
import { apiFetch, download, jsonBody, useApi } from './api'
import { Page, Card, ErrorBox, Notice, Spinner, Stat } from './ui'
import { useAuth } from './auth'
import { money, num, today } from './theme'
import { whatsapp } from './phone'

// This month and the eleven before it, as 2026-12
const months = () => {
  const [y, m] = today().split('-').map(Number)
  return Array.from({ length: 12 }, (_, i) => new Date(Date.UTC(y, m - 1 - i, 1)).toISOString().slice(0, 7))
}
const monthName = (month) => new Date(`${month}-01T00:00:00Z`).toLocaleDateString('en-MY', { month: 'long', year: 'numeric', timeZone: 'UTC' })
const dateName = (day) => new Date(`${day}T00:00:00Z`).toLocaleDateString('en-MY', { day: 'numeric', month: 'short', timeZone: 'UTC' })

function Unpriced({ boxes, manager }) {
  if (!boxes) return null
  return <div className="notice is-warn" style={{ marginBottom: 16 }}>
    <span>{num(boxes)} {boxes === 1 ? 'box has' : 'boxes have'} no price yet, so {boxes === 1 ? "it isn't" : "they aren't"} in the total.{manager ? ' Set prices under Products on Setup.' : ' Ask the dispatcher about the price.'}</span>
  </div>
}

function Price({ line, busy, onSave }) {
  const [value, setValue] = useState(null)
  if (value === null) {
    return <>
      {line.price_rm == null ? <span className="muted">No price</span> : money(line.price_rm)}
      <button type="button" className="btn btn-quiet btn-sm no-print price-edit" onClick={() => setValue(String(line.price_rm ?? ''))}>
        <Pencil size={13} aria-hidden="true" /><span className="sr-only">Change the price of {line.product}, {dateName(line.day)}</span>
      </button>
    </>
  }
  return (
    <form className="price-form" onSubmit={e => { e.preventDefault(); onSave(line, Number(value), () => setValue(null)) }}>
      <input className="input" type="number" required autoFocus min="0" max="100000" step="0.01" inputMode="decimal" aria-label="Price a box (RM)" value={value} onChange={e => setValue(e.target.value)} />
      <button type="submit" className="btn btn-sm" disabled={busy}>Save</button>
      <button type="button" className="btn btn-quiet btn-sm" onClick={() => setValue(null)}>Cancel</button>
    </form>
  )
}

// One shop's month on paper: what arrived, what it costs, and how to pay
function Statement({ path, month, manager }) {
  const statement = useApi(path)
  const [busy, setBusy] = useState(false)
  const [status, setStatus] = useState(null)
  const s = statement.data || (statement.previous?.month === month ? statement.previous : null)
  if (statement.error) return <ErrorBox message={statement.error} onRetry={statement.reload} />
  if (!s) return <div className="skeleton" style={{ height: 220 }} />

  const savePrice = async (line, price_rm, done) => {
    setBusy(true)
    setStatus(null)
    try {
      await apiFetch(`/api/orders/${line.order_id}/price`, jsonBody('PUT', { price_rm }))
      done()
      statement.refresh()
    } catch (err) {
      setStatus({ ok: false, text: err.message })
    } finally {
      setBusy(false)
    }
  }
  const { business: b, customer: c, total } = s
  const text = `Hello ${c.name}, your ${b.business_name || 'delivery'} statement for ${monthName(month)}: ${num(total.boxes)} boxes, ${money(total.amount_rm)}.${b.payment_details ? `\n\n${b.payment_details}` : ''}`

  return (
    <>
      <div className="report-actions no-print" style={{ marginBottom: 14 }}>
        <button type="button" className="btn" onClick={() => window.print()}><Printer size={17} aria-hidden="true" /> Print or save as PDF</button>
        {manager && c.phone && total.boxes > 0 && (
          <a className="btn btn-quiet" href={whatsapp(c.phone, text)} target="_blank" rel="noreferrer"><MessageCircle size={17} aria-hidden="true" /> Send the total on WhatsApp</a>
        )}
      </div>
      <Unpriced boxes={total.unpriced_boxes} manager={manager} />
      <Notice status={status} style={{ marginBottom: 14 }} />
      <Card className="paper">
        <div className="paper-head">
          <div>
            <h2>Statement for {monthName(month)}</h2>
            <p><strong>{c.name}</strong><br /><span className="muted">{[c.customer_id, c.state].filter(Boolean).join(', ')}</span></p>
          </div>
          <div className="paper-from">
            <strong>{b.business_name || 'GreenLogistics'}</strong>
            {b.business_details && <p>{b.business_details}</p>}
          </div>
        </div>
        {s.lines.length === 0 ? <p className="muted">Nothing was delivered in {monthName(month)}.</p> : (
          <table className="table table-cards">
            <thead><tr><th>Delivered</th><th>Product</th><th className="num">Boxes</th><th className="num">Price a box</th><th className="num">Amount</th></tr></thead>
            <tbody>
              {s.lines.map(line => (
                <tr key={line.order_id}>
                  <td>{dateName(line.day)}</td>
                  <td><strong>{line.product}</strong></td>
                  <td className="num" data-label="Boxes">{num(line.boxes)}</td>
                  <td className="num" data-label="Price a box"><div>{manager ? <Price line={line} busy={busy} onSave={savePrice} /> : line.price_rm == null ? <span className="muted">No price</span> : money(line.price_rm)}</div></td>
                  <td className="num" data-label="Amount">{line.amount_rm == null ? '-' : money(line.amount_rm)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <p className="paper-total"><span>Total, {num(total.boxes)} boxes</span> <strong>{money(total.amount_rm)}</strong></p>
        {b.payment_details && <div className="paper-pay"><strong>How to pay</strong><p>{b.payment_details}</p></div>}
        <p className="small muted" style={{ margin: 0 }}>Boxes sent back are not charged. This is a statement, not a tax invoice.</p>
      </Card>
    </>
  )
}

function AllShops({ month, onOpen }) {
  const all = useApi(`/api/statements?month=${month}`)
  const [saving, setSaving] = useState(false)
  const [status, setStatus] = useState(null)
  if (all.error) return <ErrorBox message={all.error} onRetry={all.reload} />
  if (!all.data) return <div className="skeleton" style={{ height: 220 }} />
  const { customers, total } = all.data

  const save = async () => {
    setSaving(true)
    setStatus(null)
    try {
      await download(`/api/statements.csv?month=${month}`, `greenlogistics-${month}.csv`)
    } catch (err) {
      setStatus({ ok: false, text: err.message })
    } finally {
      setSaving(false)
    }
  }
  if (!customers.length) return <Card><p className="muted" style={{ margin: 0 }}>Nothing was delivered in {monthName(month)}. Statements fill up as drivers hand over boxes.</p></Card>
  return (
    <>
      <div className="board-stats">
        <Stat label="Delivered" value={money(total.amount_rm)} hint={monthName(month)} />
        <Stat label="Boxes" value={num(total.boxes)} hint={`${customers.length} ${customers.length === 1 ? 'shop' : 'shops'}`} />
      </div>
      <Unpriced boxes={total.unpriced_boxes} manager />
      <Notice status={status} style={{ marginBottom: 14 }} />
      <Card flush title="Shops" aside={<button type="button" className="btn btn-quiet btn-sm" disabled={saving} aria-busy={saving} onClick={save}>{saving ? <Spinner /> : <Download size={14} aria-hidden="true" />} All lines (CSV)</button>}>
        <div className="table-wrap">
          <table className="table table-cards">
            <thead><tr><th>Customer</th><th className="num">Boxes</th><th className="num">Amount</th><th><span className="sr-only">Actions</span></th></tr></thead>
            <tbody>
              {customers.map(c => (
                <tr key={c.customer_id}>
                  <td><strong>{c.name}</strong></td>
                  <td className="num" data-label="Boxes">{num(c.boxes)}</td>
                  <td className="num" data-label="Amount">{money(c.amount_rm)}</td>
                  <td className="row-actions"><button type="button" className="btn btn-quiet btn-sm" onClick={() => onOpen(c.customer_id)}>Open<span className="sr-only"> the statement of {c.name}</span></button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
    </>
  )
}

export default function StatementsPage() {
  const { user } = useAuth()
  const buyer = user.role === 'buyer'
  const [params, setParams] = useSearchParams()
  const choices = months()
  const month = choices.includes(params.get('month')) ? params.get('month') : choices[0]
  const shop = params.get('shop')
  const path = buyer ? `/api/statements/mine?month=${month}` : `/api/statements/${encodeURIComponent(shop)}?month=${month}`
  return (
    <Page icon={<ReceiptText size={22} />} title={buyer ? 'My statement' : 'Statements'}
      intro={buyer ? 'What you received each month, and what it comes to.' : 'What each shop received in a month, and what it owes. Only boxes that were handed over count.'}>
      <div className="report-tools no-print">
        <div className="field">
          <label htmlFor="st-month">Month</label>
          <select id="st-month" className="input" value={month} onChange={e => setParams(shop ? { shop, month: e.target.value } : { month: e.target.value })}>
            {choices.map(m => <option key={m} value={m}>{monthName(m)}</option>)}
          </select>
        </div>
        {!buyer && shop && <button type="button" className="btn btn-quiet btn-sm" onClick={() => setParams({ month })}><ArrowLeft size={14} aria-hidden="true" /> All shops</button>}
      </div>
      {buyer || shop ? <Statement key={path} path={path} month={month} manager={!buyer} /> : <AllShops key={month} month={month} onOpen={id => setParams({ shop: id, month })} />}
    </Page>
  )
}
