import { CountUp } from './motion'

// Small shared components so every page looks the same.

export function Stat({ label, value, hint, tone, hero, span }) {
  const cls = ['stat', tone && `is-${tone}`, hero && 'is-hero', span && 'span-2'].filter(Boolean).join(' ')
  return (
    <div className={cls}>
      <div className="stat-label">{label}</div>
      <div className="stat-value">{typeof value === 'string' || typeof value === 'number' ? <CountUp value={value} /> : value}</div>
      {hint && <div className="stat-hint">{hint}</div>}
    </div>
  )
}

export function Page({ title, intro, icon, children }) {
  return (
    <div className="page">
      <header className="page-head">
        <div className="page-head-icon" aria-hidden="true">{icon}</div>
        <div>
          <h1>{title}</h1>
          {intro && <p>{intro}</p>}
        </div>
      </header>
      {children}
    </div>
  )
}

export function Card({ children, flush, className = '', title, aside }) {
  return (
    <section className={`card ${flush ? 'card-flush' : ''} ${className}`}>
      {title && (flush
        ? <div className="card-head"><h2>{title}</h2>{aside && <span>{aside}</span>}</div>
        : <h2>{title}</h2>)}
      {children}
    </section>
  )
}

export function ErrorBox({ message, onRetry, title = "This didn't load" }) {
  return (
    <div className="error-box" role="alert">
      <h3>{title}</h3>
      <p>{message}</p>
      {onRetry && <button type="button" className="btn btn-quiet" onClick={onRetry}>Try again</button>}
    </div>
  )
}

export function Spinner() {
  return <span className="spinner" aria-hidden="true" />
}
