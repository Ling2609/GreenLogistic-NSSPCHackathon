// Shared colours, styles and number formats.
export const colors = {
  bg: '#1e1e2f', panel: '#2a2a40', border: '#444', text: '#fff', muted: '#aaa',
  green: '#A9D08E', blue: '#3357FF', red: '#FF5733', amber: '#FFB533',
}

export const optionColors = { A: '#FF8a70', B: '#6FA8FF', C: '#A9D08E' }

export const inputStyle = {
  width: '100%', padding: '10px', borderRadius: '6px', border: '1px solid #555',
  backgroundColor: colors.bg, color: 'white',
}

export const labelStyle = { display: 'block', marginBottom: '5px', fontSize: '14px', color: '#ccc' }

export const rm = (n) => `RM ${Number(n || 0).toLocaleString('en-MY', { maximumFractionDigits: 0 })}`
export const num = (n, digits = 0) => Number(n || 0).toLocaleString('en-MY', { maximumFractionDigits: digits })

export function buttonStyle(active = true) {
  return {
    padding: '8px 16px', backgroundColor: active ? colors.blue : '#444', color: 'white', border: 'none',
    borderRadius: '6px', cursor: active ? 'pointer' : 'default', fontWeight: 'bold',
  }
}

export const th = { padding: '10px 12px', fontWeight: 'normal', color: '#ccc', textAlign: 'left', borderBottom: `2px solid ${colors.border}` }
export const td = { padding: '10px 12px', borderBottom: '1px solid #333' }
