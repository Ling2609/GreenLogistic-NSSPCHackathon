// Small shared components so every page looks the same.
import { colors, buttonStyle } from './theme'

export function Kpi({ label, value, hint, accent = colors.blue }) {
  return (
    <div style={{ backgroundColor: colors.bg, padding: '12px', borderRadius: '8px', borderLeft: `4px solid ${accent}` }}>
      <div style={{ color: colors.muted, fontSize: '11px', textTransform: 'uppercase', letterSpacing: '0.5px' }}>{label}</div>
      <div style={{ fontSize: '20px', fontWeight: 'bold', marginTop: '4px' }}>{value}</div>
      {hint && <div style={{ color: colors.muted, fontSize: '12px', marginTop: '2px' }}>{hint}</div>}
    </div>
  )
}

export function Page({ title, intro, icon, children, wide = false }) {
  return (
    <div style={{ padding: '30px', maxWidth: wide ? '1100px' : '820px', margin: '0 auto', color: 'white' }}>
      <h2 style={{ color: colors.green, borderBottom: `1px solid ${colors.border}`, paddingBottom: '10px', display: 'flex', alignItems: 'center', gap: '10px' }}>
        {icon} {title}
      </h2>
      {intro && <p style={{ color: colors.muted, marginBottom: '25px' }}>{intro}</p>}
      {children}
    </div>
  )
}

export function Card({ children, style }) {
  return (
    <div style={{ backgroundColor: colors.panel, padding: '20px', borderRadius: '12px', border: `1px solid ${colors.border}`, marginBottom: '20px', ...style }}>
      {children}
    </div>
  )
}

export function ErrorBox({ message, onRetry }) {
  return (
    <div role="alert" style={{ backgroundColor: colors.panel, border: `1px solid ${colors.red}`, borderRadius: '10px', padding: '16px', color: '#ccc' }}>
      <div style={{ color: '#FF8a70', fontWeight: 'bold', marginBottom: '6px' }}>Something didn't load</div>
      <div style={{ fontSize: '13px', marginBottom: onRetry ? '12px' : 0 }}>{message}</div>
      {onRetry && <button type="button" onClick={onRetry} style={buttonStyle()}>Try again</button>}
    </div>
  )
}
