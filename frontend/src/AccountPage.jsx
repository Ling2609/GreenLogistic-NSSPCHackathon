import { useState } from 'react'
import { KeyRound } from 'lucide-react'
import { apiFetch } from './api'
import { Page, Card, Spinner, Notice } from './ui'
import { useAuth } from './auth'
import LanguagePicker from './LanguagePicker'
import { canTranslate, t } from './i18n'

// Your own account: who you're signed in as, and a new password.
export default function AccountPage() {
  const { user } = useAuth()
  const [form, setForm] = useState({ current: '', next: '', again: '' })
  const [busy, setBusy] = useState(false)
  const [status, setStatus] = useState(null)
  const set = (k) => (e) => setForm({ ...form, [k]: e.target.value })

  const submit = async (e) => {
    e.preventDefault()
    if (form.next !== form.again) { setStatus({ ok: false, text: t("The two new passwords don't match.") }); return }
    setBusy(true)
    setStatus(null)
    try {
      await apiFetch('/api/auth/password', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ current_password: form.current, new_password: form.next }) })
      setStatus({ ok: true, text: t('Password changed. Use the new one next time you sign in.') })
      setForm({ current: '', next: '', again: '' })
    } catch (err) {
      setStatus({ ok: false, text: t(err.message) })
    } finally {
      setBusy(false)
    }
  }

  return (
    <Page icon={<KeyRound size={22} />} title={t('My account')} intro={t('Signed in as {name} ({email}).', { name: user.name, email: user.email })}>
      {canTranslate(user.role) && <Card title={t('Language')}><LanguagePicker /></Card>}
      <Card title={t('Change password')}>
        <form className="form-grid" onSubmit={submit} style={{ maxWidth: 760 }}>
          <div className="field"><label htmlFor="pw-cur">{t('Current password')}</label><input id="pw-cur" className="input" type="password" required autoComplete="current-password" value={form.current} onChange={set('current')} /></div>
          <div className="field"><label htmlFor="pw-new">{t('New password')}</label><input id="pw-new" className="input" type="password" required minLength={8} autoComplete="new-password" value={form.next} onChange={set('next')} /><span className="small muted">{t('At least 8 characters.')}</span></div>
          <div className="field"><label htmlFor="pw-again">{t('New password again')}</label><input id="pw-again" className="input" type="password" required minLength={8} autoComplete="new-password" value={form.again} onChange={set('again')} /></div>
          <div className="form-actions">
            <button type="submit" className="btn" disabled={busy} aria-busy={busy}>{busy && <Spinner />} {t('Change password')}</button>
            <Notice status={status} />
          </div>
        </form>
      </Card>
      <p className="small muted">{t('Forgot your password? Ask your dispatcher to set a new one.')}</p>
    </Page>
  )
}
