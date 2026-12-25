import { useState } from 'react'
import { Users, UserPlus, Pencil, Save } from 'lucide-react'
import { apiFetch, jsonBody, useApi } from './api'
import { Page, Card, ErrorBox, Spinner, Notice } from './ui'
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
  const [editing, setEditing] = useState(null) // the account being changed
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value })
  const link = linkFor[form.role]
  const choices = link && catalog.data ? {
    farm_id: catalog.data.farms.map(f => [f.farm_id, f.farm_name || f.farm_id]),
    hub_id: catalog.data.hubs.map(h => [h.hub_id, h.hub_name]),
    customer_id: catalog.data.customers.map(c => [c.customer_id, `${c.customer_name}${c.state ? `, ${c.state}` : ''}`]),
  }[link[0]] : []

  const submit = async (e) => {
    e.preventDefault()
    setBusy(true)
    setStatus(null)
    const body = { name: form.name, role: form.role }
    if (link) body[link[0]] = form[link[0]] || null
    try {
      if (editing) {
        const u = await apiFetch(`/api/users/${editing.id}`, jsonBody('PATCH', body))
        setStatus({ ok: true, text: `Saved ${u.name}'s account.` })
        stop()
        users.reload()
        return
      }
      Object.assign(body, { email: form.email, password: form.password })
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

  const edit = (u) => {
    setEditing(u)
    setForm({ ...empty, name: u.name, email: u.email, role: u.role, farm_id: u.farm_id || '', hub_id: u.hub_id || '', customer_id: u.customer_id || '' })
    setStatus(null)
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }
  const stop = () => { setEditing(null); setForm(empty) }

  const names = catalog.data ? Object.fromEntries([
    ...catalog.data.farms.map(f => [f.farm_id, f.farm_name || f.farm_id]),
    ...catalog.data.hubs.map(h => [h.hub_id, h.hub_name]),
    ...catalog.data.customers.map(c => [c.customer_id, c.customer_name]),
  ]) : {}

  const resetPassword = async (u) => {
    const pw = window.prompt(`New password for ${u.name} (at least 8 characters). They'll be signed out everywhere and use this next time.`)
    if (pw === null) return
    if (pw.length < 8) { setStatus({ ok: false, text: 'Passwords need at least 8 characters. Nothing changed.' }); return }
    try {
      await apiFetch(`/api/users/${u.id}`, { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ password: pw }) })
      setStatus({ ok: true, text: `New password set for ${u.email}. Share it with them directly.` })
    } catch (err) {
      setStatus({ ok: false, text: err.message })
    }
  }

  const toggle = async (u) => {
    if (u.active && !window.confirm(`Turn off ${u.name}'s account? They're signed out and can't sign in until you turn it back on.`)) return
    try {
      await apiFetch(`/api/users/${u.id}`, { method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ active: !u.active }) })
      users.reload()
    } catch (err) {
      setStatus({ ok: false, text: err.message })
    }
  }

  return (
    <Page icon={<Users size={22} />} title="Accounts"
      intro="Who can sign in and what they see. Dispatchers run everything; farm managers see what to load and set their supply; hub operators see trucks in and out; buyers place their own orders; drivers see their runs.">
      <Card title={editing ? `Change ${editing.name}'s account` : 'Add an account'}>
        <form className="form-grid" onSubmit={submit}>
          <div className="field"><label htmlFor="u-name">Name</label><input id="u-name" className="input" required value={form.name} onChange={set('name')} /></div>
          <div className="field"><label htmlFor="u-email">Email</label><input id="u-email" className="input" type="email" required disabled={Boolean(editing)} value={form.email} onChange={set('email')} /></div>
          <div className="field">
            <label htmlFor="u-role">Role</label>
            <select id="u-role" className="input" value={form.role} disabled={editing?.id === me.id} onChange={set('role')}>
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
          {!editing && <div className="field"><label htmlFor="u-pw">Starting password</label><input id="u-pw" className="input" type="password" minLength={8} required autoComplete="new-password" value={form.password} onChange={set('password')} /></div>}
          <div className="form-actions">
            <button type="submit" className="btn" disabled={busy} aria-busy={busy}>{busy ? <Spinner /> : editing ? <Save size={17} aria-hidden="true" /> : <UserPlus size={17} aria-hidden="true" />} {editing ? 'Save changes' : busy ? 'Creating…' : 'Create account'}</button>
            {editing && <button type="button" className="btn btn-quiet" onClick={stop}>Cancel editing</button>}
            <Notice status={status} />
          </div>
        </form>
      </Card>
      <Card flush title="Everyone who can sign in" aside={users.data ? `${users.data.length} accounts` : null}>
        {users.error ? <div style={{ padding: '0 22px 22px' }}><ErrorBox message={users.error} onRetry={users.reload} /></div> : (
          <div className="table-wrap">
            <table className="table table-cards">
              <thead><tr><th>Name</th><th>Email</th><th>Role</th><th>Linked to</th><th>Status</th><th></th></tr></thead>
              <tbody>
                {users.data?.map(u => (
                  <tr key={u.id}>
                    <td><strong>{u.name}</strong></td>
                    <td data-label="Email">{u.email}</td>
                    <td data-label="Role">{roleNames[u.role]}</td>
                    <td data-label="Linked to">{(u.farm_id || u.hub_id || u.customer_id) ? (names[u.farm_id || u.hub_id || u.customer_id] || u.farm_id || u.hub_id || u.customer_id) : <span className="muted">None</span>}</td>
                    <td data-label="Status"><span className={`pill ${u.active ? 'is-ok' : 'is-bad'}`}>{u.active ? 'Active' : 'Turned off'}</span></td>
                    <td className="row-actions">
                      <button type="button" className="btn btn-quiet btn-sm" onClick={() => edit(u)}><Pencil size={14} aria-hidden="true" /> Change</button>
                      <button type="button" className="btn btn-quiet btn-sm" onClick={() => resetPassword(u)}>Reset password</button>
                      {u.id !== me.id && <button type="button" className="btn btn-quiet btn-sm" onClick={() => toggle(u)}>{u.active ? 'Turn off' : 'Turn on'}</button>}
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
