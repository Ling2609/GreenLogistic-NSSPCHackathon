import { useEffect, useState } from 'react'
import { LogIn } from 'lucide-react'
import { apiFetch, jsonBody, setToken } from './api'
import { Spinner } from './ui'
import { readQueue } from './driverQueue'
import LanguagePicker from './LanguagePicker'
import { t } from './i18n'

const demo = [
  ['dispatcher@demo.local', 'Dispatcher'],
  ['farm@demo.local', 'Farm manager'],
  ['hub@demo.local', 'Hub operator'],
  ['buyer@demo.local', 'Buyer'],
  ['driver@demo.local', 'Driver'],
]

export default function LoginPage({ onSignedIn, ended }) {
  const [email, setEmail] = useState(ended?.email || '')
  const unsent = ended ? readQueue(ended.id).length : 0
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [showDemo, setShowDemo] = useState(false)
  const [setup, setSetup] = useState(false) // nobody can sign in yet: make the first account
  const [name, setName] = useState('')
  const [code, setCode] = useState('')
  useEffect(() => {
    // Only offer the demo accounts while they exist
    apiFetch('/api/status').then(s => { setShowDemo(Boolean(s.demo_accounts)); setSetup(Boolean(s.needs_setup)) }).catch(() => {})
  }, [])

  const submit = async (e) => {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      const res = await apiFetch(setup ? '/api/auth/setup' : '/api/auth/login',
        jsonBody('POST', setup ? { code, name, email, password } : { email, password }))
      setToken(res.token)
      onSignedIn(res.user)
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="login">
      <form className="card login-card" onSubmit={submit}>
        <div className="brand-mark" style={{ marginBottom: 18 }}>
          <svg width="30" height="30" viewBox="0 0 28 28" fill="none" aria-hidden="true">
            <path d="M5 23C5 12 12 5 23 5c0 11-7 18-18 18Z" fill="#e1ede4" stroke="#2f6b4f" strokeWidth="2" strokeLinejoin="round" />
            <path d="M8 20c4-4 7-7 11-11" stroke="#2f6b4f" strokeWidth="2" strokeLinecap="round" strokeDasharray="2.5 3" />
            <circle cx="8" cy="20" r="2.2" fill="#2f6b4f" /><circle cx="19" cy="9" r="2.2" fill="#2f6b4f" />
          </svg>
          GreenLogistics
        </div>
        <h1>{setup ? 'Set up GreenLogistics' : t('Sign in')}</h1>
        <p className="muted small" style={{ margin: '4px 0 18px' }}>
          {setup ? 'Create the first dispatcher account. You add everyone else from inside.' : t('Plan deliveries from highland farms to customers.')}
        </p>
        {ended && !setup && (
          <div role="status" className="notice is-warn" style={{ marginBottom: 14 }}>
            <span>{t('Your session has ended. Sign in again to go on.')}{unsent > 0 && ` ${t("{n} {n:delivery update is|delivery updates are} safe on this phone and sent after you sign in.", { n: unsent })}`}</span>
          </div>
        )}
        {!setup && <LanguagePicker />}
        {setup && <>
          <div className="field" style={{ marginBottom: 14 }}>
            <label htmlFor="setup-code">Setup code</label>
            <input id="setup-code" className="input" autoComplete="off" autoCapitalize="characters" required maxLength={40} value={code} onChange={e => setCode(e.target.value)} />
            <span className="small muted">It's in the server log. With Docker: <code>docker compose logs api</code></span>
          </div>
          <div className="field" style={{ marginBottom: 14 }}>
            <label htmlFor="setup-name">Your name</label>
            <input id="setup-name" className="input" autoComplete="name" required maxLength={120} value={name} onChange={e => setName(e.target.value)} />
          </div>
        </>}
        <div className="field" style={{ marginBottom: 14 }}>
          <label htmlFor="login-email">{t('Email')}</label>
          <input id="login-email" className="input" type="email" autoComplete="username" autoFocus required value={email} onChange={e => setEmail(e.target.value)} />
        </div>
        <div className="field" style={{ marginBottom: 18 }}>
          <label htmlFor="login-pw">{t('Password')}</label>
          <input id="login-pw" className="input" type="password" autoComplete={setup ? 'new-password' : 'current-password'} minLength={setup ? 8 : undefined} required value={password} onChange={e => setPassword(e.target.value)} />
        </div>
        <button type="submit" className="btn" style={{ width: '100%' }} disabled={busy} aria-busy={busy}>
          {busy ? <Spinner /> : <LogIn size={17} aria-hidden="true" />} {setup ? (busy ? 'Creating account…' : 'Create account') : busy ? t('Signing in…') : t('Sign in')}
        </button>
        {error && <div role="alert" className="notice is-bad" style={{ marginTop: 14 }}>{t(error)}</div>}
        {setup ? <p className="small muted" style={{ margin: '14px 0 0' }}>Use at least 8 characters for the password.</p>
          : <p className="small muted" style={{ margin: '14px 0 0' }}>{t('Forgot your password? Ask your dispatcher to set a new one.')}</p>}
        {showDemo && <details className="login-demo">
          <summary>Demo accounts</summary>
          <p className="small muted">Password for all of them: <code>greenlogistics</code>. Turn these off before real use.</p>
          <div className="login-demo-list">
            {demo.map(([e, label]) => (
              <button key={e} type="button" className="btn btn-quiet" onClick={() => { setEmail(e); setPassword('greenlogistics') }}>{label}</button>
            ))}
          </div>
        </details>}
      </form>
    </div>
  )
}
