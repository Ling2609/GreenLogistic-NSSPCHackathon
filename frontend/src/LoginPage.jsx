import { useEffect, useState } from 'react'
import { LogIn } from 'lucide-react'
import { apiFetch, setToken } from './api'
import { Spinner } from './ui'

const demo = [
  ['dispatcher@demo.local', 'Dispatcher'],
  ['farm@demo.local', 'Farm manager'],
  ['hub@demo.local', 'Hub operator'],
  ['buyer@demo.local', 'Buyer'],
  ['driver@demo.local', 'Driver'],
]

export default function LoginPage({ onSignedIn }) {
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [showDemo, setShowDemo] = useState(false)
  useEffect(() => {
    // Only offer the demo accounts while they exist
    apiFetch('/api/status').then(s => setShowDemo(Boolean(s.demo_accounts))).catch(() => {})
  }, [])

  const submit = async (e) => {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      const res = await apiFetch('/api/auth/login', {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ email, password }),
      })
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
        <h1>Sign in</h1>
        <p className="muted small" style={{ margin: '4px 0 18px' }}>Plan deliveries from highland farms to customers.</p>
        <div className="field" style={{ marginBottom: 14 }}>
          <label htmlFor="login-email">Email</label>
          <input id="login-email" className="input" type="email" autoComplete="username" autoFocus required value={email} onChange={e => setEmail(e.target.value)} />
        </div>
        <div className="field" style={{ marginBottom: 18 }}>
          <label htmlFor="login-pw">Password</label>
          <input id="login-pw" className="input" type="password" autoComplete="current-password" required value={password} onChange={e => setPassword(e.target.value)} />
        </div>
        <button type="submit" className="btn" style={{ width: '100%' }} disabled={busy} aria-busy={busy}>
          {busy ? <Spinner /> : <LogIn size={17} aria-hidden="true" />} {busy ? 'Signing in…' : 'Sign in'}
        </button>
        {error && <div role="alert" className="notice is-bad" style={{ marginTop: 14 }}>{error}</div>}
        <p className="small muted" style={{ margin: '14px 0 0' }}>Forgot your password? Ask your dispatcher to set a new one.</p>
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
