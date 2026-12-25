import { useEffect, useState } from 'react'
import { SlidersHorizontal, RotateCcw } from 'lucide-react'
import { useApi } from './api'
import { Page, Card, ErrorBox, Stat, Spinner } from './ui'
import { optionColors, optionNames, rm, num } from './theme'
import { GroupedBarChart } from './charts'
import TrendsCard from './TrendsCard'

const sliders = [
  { key: 'demand_mult', label: 'Demand', min: 0.5, max: 2, step: 0.05, fmt: v => `${Math.round(v * 100)}%` },
  { key: 'fuel_price_rm', label: 'Diesel price', min: 1.5, max: 4, step: 0.05, fmt: v => `RM ${v.toFixed(2)} a litre` },
  { key: 'time_mult', label: 'Travel time', min: 0.8, max: 2, step: 0.05, fmt: v => `${Math.round(v * 100)}%` },
  { key: 'deliveries_per_week', label: 'Deliveries per week', min: 1, max: 7, step: 1, fmt: v => `${v}` },
  { key: 'yield_shock', label: 'Supply left at the hit farms', min: 0.1, max: 1, step: 0.05, fmt: v => `${Math.round(v * 100)}%` },
]

function MethodNote({ status }) {
  const road = status.distances?.source === 'osrm'
  return (
    <p className="small muted method-note">
      {road
        ? 'Distances come from the road network (OSRM).'
        : `Distances are straight-line estimates times ${status.distances?.road_factor ?? 1.3} for road detours.`}
      {' '}
      {status.solver === 'ortools'
        ? 'Truck routes are optimised with OR-Tools, keeping the simple nearest-stop plan whenever it is cheaper.'
        : 'Truck routes visit the nearest stop that still fits next.'}
    </p>
  )
}

function SettingsPage() {
  const meta = useApi('/api/scenarios')
  const all = useApi('/api/compare/all')
  const status = useApi('/api/status')
  const [scenarioId, setScenarioId] = useState('S0')
  const [overrides, setOverrides] = useState({})
  // Re-plan once the slider settles instead of on every step
  const [settled, setSettled] = useState({})
  useEffect(() => {
    const t = setTimeout(() => setSettled(overrides), 300)
    return () => clearTimeout(t)
  }, [overrides])

  const scenarios = meta.data?.scenarios || []
  const base = scenarios.find(s => s.id === scenarioId)
  const value = (key) => overrides[key] ?? base?.[key] ?? 1
  const query = new URLSearchParams({ scenario: scenarioId })
  Object.entries(settled).forEach(([k, v]) => query.set(k, v))
  const custom = useApi(base ? `/api/compare?${query}` : null)
  const result = custom.data || (custom.error ? null : custom.previous)
  const changed = Object.keys(overrides).length > 0

  const pickScenario = (id) => { setScenarioId(id); setOverrides({}); setSettled({}) }

  return (
    <Page icon={<SlidersHorizontal size={22} />} title="What-if"
      intro="Start from a preset scenario, move the sliders, and see how each way of distributing holds up. Costs are per week.">
      {meta.error && <ErrorBox title="Scenarios didn't load" message={meta.error} onRetry={meta.reload} />}

      <Card>
        <div className="slider-grid">
          <div className="field">
            <label htmlFor="sim-scenario">Start from</label>
            <select id="sim-scenario" className="input" value={scenarioId} onChange={e => pickScenario(e.target.value)}>
              {scenarios.map(s => <option key={s.id} value={s.id}>{s.id}: {s.name}</option>)}
            </select>
            {base?.shock_location && <span className="small muted">Some of its supply is lost.</span>}
          </div>
          {sliders.map(s => (
            <div key={s.key} className="field">
              <label htmlFor={`sim-${s.key}`}>{s.label}: <span className="slider-value">{s.fmt(Number(value(s.key)))}</span></label>
              <input id={`sim-${s.key}`} type="range" min={s.min} max={s.max} step={s.step} value={value(s.key)}
                disabled={s.key === 'yield_shock' && !base?.shock_location}
                title={s.key === 'yield_shock' && !base?.shock_location ? 'Pick a supply shock scenario to use this' : undefined}
                onChange={e => setOverrides({ ...overrides, [s.key]: Number(e.target.value) })} />
            </div>
          ))}
        </div>
        <div className="form-actions" style={{ marginTop: 18 }}>
          <button type="button" className="btn btn-quiet" disabled={!changed} onClick={() => setOverrides({})}>
            <RotateCcw size={16} aria-hidden="true" /> Reset sliders
          </button>
          {custom.loading && <span className="small muted" role="status" style={{ display: 'inline-flex', gap: 8, alignItems: 'center' }}><Spinner /> Re-planning</span>}
        </div>
      </Card>

      {custom.error && <ErrorBox title="The comparison didn't load" message={custom.error} onRetry={custom.reload} />}
      {result && (
        <div className="option-grid">
          {Object.entries(result.options).map(([o, s]) => (
            <section key={o} className={`card option-card ${result.cheapest === o ? 'is-best' : ''}`} style={{ '--opt': optionColors[o], marginBottom: 0 }}>
              <h3>
                <span style={{ color: optionColors[o] }}>{o}. {optionNames[o]}</span>
                {result.cheapest === o && <span className="pill is-ok">Cheapest</span>}
              </h3>
              <div className="stack">
                <Stat label="Cost per week" value={rm(s.cost_rm)} hint={`${rm(s.cost_per_box_rm)} a box`} />
                <Stat label="Truck trips and CO2" value={`${num(s.trucks)} trips`} hint={`${num(s.co2_kg / 1000, 1)} t CO2, ${num(s.km)} km`} />
                {o === 'C' && (
                  <Stat label="Hubs" value={result.hubs_opened.length ? result.hub_names.join(', ') : 'None'}
                    hint={s.hub_cost_rm ? `${rm(s.hub_cost_rm)} a week` : 'No hub saves money here'} />
                )}
                <Stat label="Service" tone={s.unserved_boxes ? 'warn' : undefined} value={`${s.on_time_pct}% on time`}
                  hint={`${num(s.unserved_boxes)} boxes short, ${num(s.spoiled_boxes, 1)} spoiled, if every run has a truck free`} />
              </div>
            </section>
          ))}
        </div>
      )}

      <TrendsCard scenarioId={scenarioId} />

      {all.data && (
        <Card>
          <GroupedBarChart title="Cost per box in each preset scenario (RM)"
            series={Object.keys(all.data.results[0].options).map(o => ({ id: o, label: optionNames[o], color: optionColors[o] }))}
            groups={all.data.results.map(r => ({
              id: r.scenario.id, label: r.scenario.id, title: `${r.scenario.id}: ${r.scenario.name}`,
              values: Object.fromEntries(Object.entries(r.options).map(([o, s]) => [o, s.cost_per_box_rm])),
            }))}
            yFmt={v => num(v, 1)} tipFmt={v => `RM ${num(v, 2)} a box`} selected={scenarioId} onSelect={pickScenario} />
        </Card>
      )}

      <Card flush title="Every preset scenario" aside="Select a row to start from it">
        {all.error && <div style={{ padding: '0 22px 22px' }}><ErrorBox message={all.error} onRetry={all.reload} /></div>}
        {all.loading && <div style={{ padding: '0 22px 22px', display: 'grid', gap: 8 }}>{[0, 1, 2].map(i => <div key={i} className="skeleton" style={{ height: 18 }} />)}</div>}
        {all.data && (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Scenario</th>
                  {Object.keys(all.data.results[0].options).map(o => <th key={o} className="num" style={{ color: optionColors[o] }}>{optionNames[o]}</th>)}
                  <th className="num">Boxes short</th>
                  <th>Hubs opened</th>
                  <th>Cheapest</th>
                </tr>
              </thead>
              <tbody>
                {all.data.results.map(r => (
                  <tr key={r.scenario.id} tabIndex={0} className={`is-clickable ${r.scenario.id === scenarioId ? 'is-selected' : ''}`}
                    onClick={() => pickScenario(r.scenario.id)}
                    onKeyDown={e => { if (e.key === 'Enter') pickScenario(r.scenario.id) }}>
                    <td><strong>{r.scenario.id}</strong> {r.scenario.name}</td>
                    {Object.values(r.options).map((s, i) => <td key={i} className="num">{rm(s.cost_rm)}</td>)}
                    <td className="num">{num(Object.values(r.options)[0].unserved_boxes)}</td>
                    <td>{r.hubs_opened.length ? r.hub_names.join(', ') : <span className="muted">None</span>}</td>
                    <td><strong style={{ color: optionColors[r.cheapest] }}>{optionNames[r.cheapest]}</strong></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      {status.data && <MethodNote status={status.data} />}
    </Page>
  )
}

export default SettingsPage
