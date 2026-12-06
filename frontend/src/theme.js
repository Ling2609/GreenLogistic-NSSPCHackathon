// Colours the map needs as values (CSS can't reach Leaflet's SVG options), and number formats.
export const optionColors = { A: '#b4483c', B: '#2e6fa7', C: '#c08a1a' }
export const optionNames = { A: 'Direct', B: 'Milk runs', C: 'Hubs' }
export const mapColors = { farm: '#2f6b4f', customer: '#2e6fa7', late: '#b03a2e', hub: '#c08a1a' }

export const rm = (n) => `RM ${Number(n || 0).toLocaleString('en-MY', { maximumFractionDigits: 0 })}`
export const num = (n, digits = 0) => Number(n || 0).toLocaleString('en-MY', { maximumFractionDigits: digits })
