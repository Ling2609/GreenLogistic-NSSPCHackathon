import { useRef, useState } from 'react'
import { Upload } from 'lucide-react'
import { API_BASE, apiFetch, authHeaders, jsonBody, useApi } from './api'
import { Card, Spinner, Notice } from './ui'

// Upload a workbook, go back to the sample data, or start empty. The API checks every sheet before it replaces anything.
export default function ImportCard({ onImported }) {
  const history = useApi('/api/imports')
  const input = useRef(null)
  const [busy, setBusy] = useState(false)
  const sample = history.data?.[0]?.source === 'sample'
  const [status, setStatus] = useState(null)

  const send = async (path, body) => {
    setBusy(true)
    setStatus(null)
    try {
      const res = await fetch(`${API_BASE}${path}`, { method: 'POST', body, headers: authHeaders() })
      const json = await res.json().catch(() => ({}))
      if (!res.ok) throw new Error(typeof json.detail === 'string' ? json.detail : `The API answered with error ${res.status}.`)
      const c = json.counts
      setStatus({ ok: true, text: `${json.message} ${c.farms} farms, ${c.customers} customers, ${c.orders} order lines${c.manual_orders_kept ? `, and ${c.manual_orders_kept} orders you added were kept` : ''}.` })
      history.reload()
      onImported?.()
    } catch (err) {
      setStatus({ ok: false, text: err.message === 'Failed to fetch' ? `Can't reach the API at ${API_BASE}.` : err.message })
    } finally {
      setBusy(false)
      if (input.current) input.current.value = ''
    }
  }

  const upload = (e) => {
    const file = e.target.files?.[0]
    if (!file) return
    if (!sample && !window.confirm(`Replace the farms, products, customers, vehicles, hubs and imported orders with ${file.name}? Orders added in the app and finished deliveries stay. Download a backup first if you may want the old data back.`)) {
      input.current.value = ''
      return
    }
    const form = new FormData()
    form.append('file', file)
    send('/api/import', form)
  }

  const startEmpty = async () => {
    const word = window.prompt('This removes every farm, product, customer, hub, order and finished delivery, and turns off the accounts tied to them. Trucks and dispatcher and driver accounts stay. It can\'t be undone. Type CLEAR to go on.')
    if (word === null) return
    setBusy(true)
    setStatus(null)
    try {
      const r = await apiFetch('/api/import/blank', jsonBody('POST', { confirm: word }))
      setStatus({ ok: true, text: r.message })
      history.reload()
      onImported?.()
    } catch (err) {
      setStatus({ ok: false, text: err.message })
    } finally {
      setBusy(false)
    }
  }

  const loadSample = () => {
    if (!sample && !window.confirm('Replace your farms, products, customers, hubs and imported orders with made-up sample data? Download a backup first if you may want your data back.')) return
    send('/api/import/sample')
  }

  const last = history.data?.[0]

  return (
    <Card title="Planning data">
      <p className="muted small" style={{ marginTop: -6 }}>
        {last ? <>Using <strong>{last.filename}</strong>, loaded {new Date(last.created_at).toLocaleString()}.</> : 'Loading…'}
        {' '}Upload a workbook (.xlsx) to replace farms, products, customers, vehicles, hubs and demand, or start empty and type in your own. Orders added here are kept when you upload.
      </p>
      <div className="form-actions">
        <input ref={input} type="file" accept=".xlsx" onChange={upload} hidden id="wb-file" />
        <button type="button" className="btn" disabled={busy} aria-busy={busy} onClick={() => input.current?.click()}>
          {busy ? <Spinner /> : <Upload size={17} aria-hidden="true" />} {busy ? 'Importing…' : 'Upload workbook'}
        </button>
        <button type="button" className="btn btn-quiet" disabled={busy} onClick={loadSample}>Use sample data</button>
        <button type="button" className="btn btn-quiet" disabled={busy} onClick={startEmpty}>Start empty</button>
        <Notice status={status} />
      </div>
    </Card>
  )
}
