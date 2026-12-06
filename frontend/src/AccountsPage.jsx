import { useState } from 'react'
import { Users, UserPlus } from 'lucide-react'
import { apiFetch, useApi } from './api'
import { Page, Card, ErrorBox, Spinner } from './ui'
import { roleNames, useAuth } from './auth'

const empty = { email: '', name: '', role: 'buyer', password: '', farm_id: '', hub_id: '', customer_id: '' }
const linkFor = { farm_manager: ['farm_id', 'Farm'], hub_operator: ['hub_id', 'Hub'], buyer: ['customer_id', 'Customer'] }

export default function AccountsPage() {
  const { user: me } = useAuth()
  const users = useApi('/api/users')
  const catalog = useApi('/api/catalog')
  const [form, setForm] = useState(empty)
  const [busy, setBusy] = useState(false)
  const [status, setStatus] = useState(null)
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value })
  const link = linkFor[form.role]
  const choices = link && catalog.data ? {
    farm_id: catalog.data.farms.map(f => [f.farm_id, f.farm_name || f.farm_id]),
    hub_id: catalog.data.hubs.map(h => [h.hub_id, h.hub_name]),
    customer_id: catalog.data.customers.map(c => [c.customer_id, `${c.customer_id} (${c.state})`]),
  }[link[0]] : []

  const submit = async (e) => {
    e.preventDefault()
    setBusy(true)
    setStatus(null)
    const body = { email: form.email, name: form.name, role: form.role, password: form.password }
    if (link && form[link[0]]) body[link[0]] = form[link[0]]
    try {
      const u = await apiFetch('/api/users', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
      setStatus({ ok: true, text: `Account created for ${u.email}. Share the password with them directly.` })
      setForm(empty)
      users.reload()
    } catch (err) {
      setStatus({ ok: false, text: err.message })
    } finally {
      setBusy(false)
    }
  }

  const toggle = async (u) => {
    try {
      await apiFetch(`/api/users/${u.id}`, { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ active: !u.active }) })
      users.reload()
    } catch (err) {
      setStatus({ ok: false, text: err.message })
    }
  }

  return (
    <Page icon={<Users size={22} />} title="Accounts"
      intro="Who can sign in and what they see. Farm managers and hub operators can view plans; buyers see and place their own orders; dispatchers run everything.">
      <Card title="Add an account">
        <form className="form-grid" onSubmit={submit}>
          <div className="field"><label htmlFor="u-name">Name</label><input id="u-name" className="input" required value={form.name} onChange={set('name')} /></div>
          <div className="field"><label htmlFor="u-email">Email</label><input id="u-email" className="input" type="email" required value={form.email} onChange={set('email')} /></div>
          <div className="field">
            <label htmlFor="u-role">Role</label>
            <select id="u-role" className="input" value={form.role} onChange={set('role')}>
              {Object.entries(roleNames).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </div>
          {link && (
            <div className="field">
              <label htmlFor="u-link">{link[1]}</label>
              <select id="u-link" className="input" required value={form[link[0]]} onChange={set(link[0])}>
                <option value="">Choose…</option>
                {choices.map(([id, label]) => <option key={id} value={id}>{label}</option>)}
              </select>
            </div>
          )}
          <div className="field"><label htmlFor="u-pw">Starting password</label><input id="u-pw" className="input" type="password" minLength={8} required autoComplete="new-password" value={form.password} onChange={set('password')} /></div>
          <div className="form-actions">
            <button type="submit" className="btn" disabled={busy} aria-busy={busy}>{busy ? <Spinner /> : <UserPlus size={17} aria-hidden="true" />} {busy ? 'Creating…' : 'Create account'}</button>
            {status && <div role="status" className={`notice ${status.ok ? 'is-ok' : 'is-bad'}`}>{status.text}</div>}
          </div>
        </form>
      </Card>
      <Card flush title="Accounts" aside={users.data ? `${users.data.length} accounts` : null}>
        {users.error ? <div style={{ padding: '0 22px 22px' }}><ErrorBox message={users.error} onRetry={users.reload} /></div> : (
          <div className="table-wrap">
            <table className="table">
              <thead><tr><th>Name</th><th>Email</th><th>Role</th><th>Linked to</th><th>Status</th><th></th></tr></thead>
              <tbody>
                {users.data?.map(u => (
                  <tr key={u.id}>
                    <td><strong>{u.name}</strong></td>
                    <td>{u.email}</td>
                    <td>{roleNames[u.role]}</td>
                    <td>{u.farm_id || u.hub_id || u.customer_id || <span className="muted">None</span>}</td>
                    <td><span className={`pill ${u.active ? 'is-ok' : 'is-bad'}`}>{u.active ? 'Active' : 'Turned off'}</span></td>
                    <td>{u.id !== me.id && <button type="button" className="btn btn-quiet" style={{ minHeight: 34 }} onClick={() => toggle(u)}>{u.active ? 'Turn off' : 'Turn on'}</button>}</td>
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
