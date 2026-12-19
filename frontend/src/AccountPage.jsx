import { useState } from 'react'
import { KeyRound } from 'lucide-react'
import { apiFetch } from './api'
import { Page, Card, Spinner } from './ui'
import { roleNames, useAuth } from './auth'

// Your own account: who you're signed in as, and a new password.
export default function AccountPage() {
  const { user } = useAuth()
  const [form, setForm] = useState({ current: '', next: '', again: '' })
  const [busy, setBusy] = useState(false)
  const [status, setStatus] = useState(null)
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value })

  const submit = async (e) => {
    e.preventDefault()
    if (form.next !== form.again) { setStatus({ ok: false, text: "The two new passwords don't match." }); return }
    setBusy(true)
    setStatus(null)
    try {
      await apiFetch('/api/auth/password', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ current_password: form.current, new_password: form.next }) })
      setStatus({ ok: true, text: 'Password changed. Use the new one next time you sign in.' })
      setForm({ current: '', next: '', again: '' })
    } catch (err) {
      setStatus({ ok: false, text: err.message })
    } finally {
      setBusy(false)
    }
  }

  return (
    <Page icon={<KeyRound size={22} />} title="My account" intro={`Signed in as ${user.name} (${user.email}), ${roleNames[user.role].toLowerCase()}.`}>
      <Card title="Change password">
        <form className="form-grid" onSubmit={submit} style={{ maxWidth: 760 }}>
          <div className="field"><label htmlFor="pw-cur">Current password</label><input id="pw-cur" className="input" type="password" required autoComplete="current-password" value={form.current} onChange={set('current')} /></div>
          <div className="field"><label htmlFor="pw-new">New password</label><input id="pw-new" className="input" type="password" required minLength={8} autoComplete="new-password" value={form.next} onChange={set('next')} /><span className="small muted">At least 8 characters.</span></div>
          <div className="field"><label htmlFor="pw-again">New password again</label><input id="pw-again" className="input" type="password" required minLength={8} autoComplete="new-password" value={form.again} onChange={set('again')} /></div>
          <div className="form-actions">
            <button type="submit" className="btn" disabled={busy} aria-busy={busy}>{busy && <Spinner />} Change password</button>
            {status && <div role="status" className={`notice ${status.ok ? 'is-ok' : 'is-bad'}`}>{status.text}</div>}
          </div>
        </form>
      </Card>
      <p className="small muted">Forgot your password? Ask a dispatcher to set a new one for you on the Accounts page.</p>
    </Page>
  )
}
