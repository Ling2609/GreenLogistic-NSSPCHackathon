import { useState } from 'react'
import { Sliders } from 'lucide-react'
import { useApi } from './api'
import { Page, Card, ErrorBox, Kpi } from './ui'
import { colors, optionColors, rm, num, inputStyle, labelStyle, th, td } from './theme'

const sliders = [
  { key: 'demand_mult', label: 'Demand', min: 0.5, max: 2, step: 0.05, fmt: v => `${Math.round(v * 100)}%` },
  { key: 'fuel_price_rm', label: 'Diesel price', min: 1.5, max: 4, step: 0.05, fmt: v => `RM ${v.toFixed(2)}/L` },
  { key: 'time_mult', label: 'Travel time', min: 0.8, max: 2, step: 0.05, fmt: v => `${Math.round(v * 100)}%` },
  { key: 'deliveries_per_week', label: 'Deliveries per week', min: 1, max: 7, step: 1, fmt: v => `${v}` },
  { key: 'yield_shock', label: 'Supply left at shocked farms', min: 0.1, max: 1, step: 0.05, fmt: v => `${Math.round(v * 100)}%` },
]

function SettingsPage() {
  const meta = useApi('/api/scenarios')
  const all = useApi('/api/compare/all')
  const [scenarioId, setScenarioId] = useState('S0')
  const [overrides, setOverrides] = useState({})

  const scenarios = meta.data?.scenarios || []
  const base = scenarios.find(s => s.id === scenarioId)
  const value = (key) => overrides[key] ?? base?.[key] ?? 1
  const query = new URLSearchParams({ scenario: scenarioId })
  Object.entries(overrides).forEach(([k, v]) => query.set(k, v))
  const custom = useApi(base ? `/api/compare?${query}` : null)

  const pickScenario = (id) => { setScenarioId(id); setOverrides({}) }

  return (
    <Page wide icon={<Sliders />} title="What-if simulations"
      intro="Stress-test the network. Start from a preset scenario, move the sliders, and see how each distribution option holds up.">
      {meta.error && <ErrorBox message={meta.error} onRetry={meta.reload} />}

      <Card>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(220px, 1fr))', gap: '18px' }}>
          <div>
            <label htmlFor="sim-scenario" style={labelStyle}>Start from</label>
            <select id="sim-scenario" value={scenarioId} onChange={e => pickScenario(e.target.value)} style={inputStyle}>
              {scenarios.map(s => <option key={s.id} value={s.id}>{s.id}: {s.name}</option>)}
            </select>
            {base?.shock_location && <div style={{ color: colors.muted, fontSize: '12px', marginTop: '6px' }}>Farms at {base.shock_location} lose supply.</div>}
          </div>
          {sliders.map(s => (
            <div key={s.key}>
              <label htmlFor={`sim-${s.key}`} style={labelStyle}>{s.label}: <strong>{s.fmt(Number(value(s.key)))}</strong></label>
              <input id={`sim-${s.key}`} type="range" min={s.min} max={s.max} step={s.step} value={value(s.key)}
                disabled={s.key === 'yield_shock' && !base?.shock_location}
                onChange={e => setOverrides({ ...overrides, [s.key]: Number(e.target.value) })} style={{ width: '100%' }} />
            </div>
          ))}
        </div>
      </Card>

      {custom.error && <ErrorBox message={custom.error} onRetry={custom.reload} />}
      {custom.data && (
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(240px, 1fr))', gap: '12px', marginBottom: '20px' }}>
          {Object.entries(custom.data.options).map(([o, s]) => (
            <div key={o} style={{ backgroundColor: colors.panel, borderRadius: '10px', padding: '12px', border: `2px solid ${custom.data.cheapest === o ? optionColors[o] : colors.border}` }}>
              <div style={{ fontWeight: 'bold', color: optionColors[o], marginBottom: '8px' }}>
                Option {o} {custom.data.cheapest === o && '(cheapest)'}
              </div>
              <div style={{ display: 'grid', gap: '8px' }}>
                <Kpi label="Cost per week" value={rm(s.cost_rm)} hint={`${rm(s.cost_per_box_rm)} per box`} accent={optionColors[o]} />
                <Kpi label="Trucks and CO2" value={`${s.trucks} trucks`} hint={`${num(s.co2_kg)} kg CO2, ${num(s.km)} km`} accent={optionColors[o]} />
                {o === 'C' && <Kpi label="Hubs" value={custom.data.hubs_opened.length ? custom.data.hubs_opened.join(', ') : 'None'} hint={s.hub_cost_rm ? `${rm(s.hub_cost_rm)} a week` : 'No hub saves money here'} accent={optionColors[o]} />}
                <Kpi label="Service" value={`${s.on_time_pct}% on time`} hint={`${num(s.unserved_boxes)} boxes unserved, ${num(s.spoiled_boxes, 1)} spoiled`} accent={optionColors[o]} />
              </div>
            </div>
          ))}
        </div>
      )}

      <Card style={{ padding: 0, overflowX: 'auto' }}>
        <h3 style={{ margin: 0, padding: '15px 15px 5px' }}>All preset scenarios</h3>
        {all.error && <div style={{ padding: '15px' }}><ErrorBox message={all.error} onRetry={all.reload} /></div>}
        {all.loading && <div style={{ padding: '15px', color: colors.muted }}>Running every scenario…</div>}
        {all.data && (
          <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: '13px' }}>
            <thead>
              <tr>
                <th style={th}>Scenario</th>
                {Object.keys(all.data.results[0].options).map(o => <th key={o} style={th}>Option {o} cost</th>)}
                {Object.keys(all.data.results[0].options).map(o => <th key={`t${o}`} style={th}>{o} trucks</th>)}
                <th style={th}>Unserved boxes</th>
                <th style={th}>Cheapest</th>
              </tr>
            </thead>
            <tbody>
              {all.data.results.map(r => (
                <tr key={r.scenario.id} onClick={() => pickScenario(r.scenario.id)} style={{ cursor: 'pointer' }}>
                  <td style={td}>{r.scenario.id}: {r.scenario.name}</td>
                  {Object.values(r.options).map((s, i) => <td key={i} style={td}>{rm(s.cost_rm)}</td>)}
                  {Object.values(r.options).map((s, i) => <td key={`t${i}`} style={td}>{s.trucks}</td>)}
                  <td style={td}>{num(Object.values(r.options)[0].unserved_boxes)}</td>
                  <td style={{ ...td, color: optionColors[r.cheapest], fontWeight: 'bold' }}>{r.cheapest}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
    </Page>
  )
}

export default SettingsPage
