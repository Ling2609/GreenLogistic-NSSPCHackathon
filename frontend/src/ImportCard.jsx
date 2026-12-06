import { useRef, useState } from 'react'
import { Upload } from 'lucide-react'
import { API_BASE, authHeaders, useApi } from './api'
import { Card, Spinner } from './ui'

// Upload the competition workbook. The API checks every sheet before it replaces anything.
export default function ImportCard({ onImported }) {
  const history = useApi('/api/imports')
  const input = useRef(null)
  const [busy, setBusy] = useState(false)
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
    const form = new FormData()
    form.append('file', file)
    send('/api/import', form)
  }

  const last = history.data?.[0]

  return (
    <Card title="Planning data">
      <p className="muted small" style={{ marginTop: -6 }}>
        {last ? <>Using <strong>{last.filename}</strong>, loaded {new Date(last.created_at).toLocaleString()}.</> : 'Loading…'}
        {' '}Upload the competition workbook (.xlsx) to replace farms, products, customers, vehicles, hubs and demand. Orders added here are kept.
      </p>
      <div className="form-actions">
        <input ref={input} type="file" accept=".xlsx" onChange={upload} hidden id="wb-file" />
        <button type="button" className="btn" disabled={busy} aria-busy={busy} onClick={() => input.current?.click()}>
          {busy ? <Spinner /> : <Upload size={17} aria-hidden="true" />} {busy ? 'Importing…' : 'Upload workbook'}
        </button>
        <button type="button" className="btn btn-quiet" disabled={busy} onClick={() => send('/api/import/sample')}>Use sample data</button>
        {status && <div role="status" className={`notice ${status.ok ? 'is-ok' : 'is-bad'}`}>{status.text}</div>}
      </div>
    </Card>
  )
}
