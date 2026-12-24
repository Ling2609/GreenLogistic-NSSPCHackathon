import { useState } from 'react'
import { MapContainer, TileLayer, CircleMarker, Polyline, Tooltip } from 'react-leaflet'
import { DrivingTruck } from './motion'
import 'leaflet/dist/leaflet.css'
import { useApi } from './api'
import { Stat, ErrorBox, Spinner } from './ui'
import { optionColors, optionNames, mapColors, rm, num } from './theme'

const legLabel = { direct: 'Delivery', linehaul: 'To hub', lastmile: 'From hub' }
const runPalette = ['#2e6fa7', '#b4483c', '#2f6b4f', '#7a4fa3', '#b07a0c', '#1f8a8a', '#a23f74', '#5b6b1f']

function LiveMapDashboard() {
  const [option, setOption] = useState('B')
  const [scenario, setScenario] = useState('S0')
  const [selectedRun, setSelectedRun] = useState(null)

  const meta = useApi('/api/scenarios')
  const planReq = useApi(`/api/plan?option=${option}&scenario=${scenario}`)
  const compareReq = useApi(`/api/compare?scenario=${scenario}`)
  const catalog = useApi('/api/catalog')
  const cat = catalog.data || catalog.previous
  const names = cat ? Object.fromEntries([
    ...cat.farms.map(f => [f.farm_id, f.farm_name || f.farm_id]),
    ...cat.hubs.map(h => [h.hub_id, h.hub_name]),
    ...cat.customers.map(c => [c.customer_id, c.customer_name]),
    ...cat.products.map(p => [p.sku_id, p.sku_name]),
    ...cat.vehicles.map(v => [v.vehicle_type_id, v.vehicle_name]),
  ]) : {}
  const n = (id) => names[id] || id

  // Keep the last plan on screen while the next one loads
  const data = planReq.data || (planReq.error ? null : planReq.previous)
  const summary = data?.summary
  const cmp = compareReq.data
  const options = meta.data ? Object.keys(meta.data.options) : ['A', 'B', 'C']
  const saving = cmp && option !== 'A' && cmp.savings_vs_A[option]
  const planKey = data ? `${data.option}-${data.scenario.id}` : 'none'

  const customers = new Map()
  data?.runs.filter(r => r.leg !== 'linehaul').forEach(r => r.stops.forEach(s => {
    const c = customers.get(s.customer_id) || { ...s, boxes: 0, runs: [] }
    c.boxes += s.boxes
    c.on_time = c.on_time && s.on_time
    c.runs.push(r.run_id)
    customers.set(s.customer_id, c)
  }))

  const choose = (fn) => (v) => { fn(v); setSelectedRun(null) }
  const retry = () => { planReq.reload(); compareReq.reload(); meta.reload() }
  const toggleRun = (id) => setSelectedRun(selectedRun === id ? null : id)

  return (
    <div className="dispatch">
      <section className="dispatch-panel" aria-label="Plan settings and results">
        <div>
          <h1>Route map</h1>
          <p className="lede">{meta.data?.options[option] || 'Pick how produce gets from farms to customers.'}</p>
        </div>

        <div className="field">
          <span className="field-label" id="opt-label">Distribution option</span>
          <div className="segmented" role="group" aria-labelledby="opt-label">
            {options.map(o => (
              <button key={o} type="button" className="segment" aria-pressed={option === o}
                style={{ '--seg-color': optionColors[o] }} onClick={() => choose(setOption)(o)}>
                {o}<small>{optionNames[o]}</small>
              </button>
            ))}
          </div>
        </div>

        <div className="field">
          <label htmlFor="scenario">Scenario</label>
          <select id="scenario" className="input" value={scenario} onChange={e => choose(setScenario)(e.target.value)}>
            {(meta.data?.scenarios || [{ id: 'S0', name: 'Normal week' }]).map(s => (
              <option key={s.id} value={s.id}>{s.id}: {s.name}</option>
            ))}
          </select>
        </div>

        {summary ? (
          <div className="stat-grid">
            <Stat hero span label="Cost per week" value={rm(summary.cost_rm)}
              hint={`${rm(summary.cost_per_box_rm)} a box${summary.hub_cost_rm ? `, ${rm(summary.hub_cost_rm)} of it for hubs` : ''}`} />
            {saving && (
              <Stat span tone={saving.cost_rm > 0 ? 'good' : undefined} label="Saved against direct shipping"
                value={rm(saving.cost_rm)} hint={`${num(saving.co2_kg)} kg less CO2, ${num(saving.trucks)} fewer truck trips`} />
            )}
            {option === 'C' && (
              <Stat span label="Hubs open" value={summary.hubs_open}
                hint={data.hubs.length ? data.hubs.map(h => h.hub_name).join(', ') : 'No hub saves money in this scenario, so this plan matches milk runs.'} />
            )}
            <Stat label="Truck trips" value={num(summary.trucks)} hint="per week" />
            <Stat label="Distance" value={`${num(summary.km)} km`} hint={`${num(summary.fuel_l)} L diesel`} />
            <Stat label="CO2" value={`${num(summary.co2_kg / 1000, 1)} t`} hint="per week" />
            <Stat label="On time" value={`${summary.on_time_pct}%`} hint={`If every run has a truck free. ${num(summary.spoiled_boxes, 1)} boxes spoiled`} />
            <Stat span tone={summary.unserved_boxes ? 'warn' : undefined} label="Boxes delivered"
              value={num(summary.boxes)}
              hint={summary.unserved_boxes ? `${num(summary.unserved_boxes)} boxes short. The list is under the map.` : 'Every order is covered.'} />
          </div>
        ) : (
          <div className="stat-grid" aria-hidden="true">
            {[0, 1, 2, 3, 4].map(i => (
              <div key={i} className="skeleton" style={{ height: i === 0 ? 92 : 74, gridColumn: i === 0 ? 'span 2' : undefined }} />
            ))}
          </div>
        )}
      </section>

      <section className="dispatch-main" aria-label="Route map">
        <div className="map-frame">
          {!data && (
            <div className="map-overlay" role={planReq.error ? 'alert' : 'status'}>
              {planReq.error
                ? <ErrorBox title="The plan didn't load" message={planReq.error} onRetry={retry} />
                : <div className="map-loading"><Spinner /> Planning routes…</div>}
            </div>
          )}
          {data && planReq.loading && <div className="map-busy" role="status"><Spinner /> Updating plan</div>}
          <MapContainer center={[3.6, 102]} zoom={7} scrollWheelZoom={false}>
            <TileLayer
              attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> &copy; <a href="https://carto.com/attributions">CARTO</a>'
              url="https://{s}.basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}{r}.png"
            />
            {data?.runs.map((r, i) => {
              const dim = selectedRun && selectedRun !== r.run_id
              const color = r.leg === 'linehaul' ? mapColors.hub : runPalette[i % runPalette.length]
              return (
                <Polyline key={`${planKey}-${r.run_id}`} positions={r.path} eventHandlers={{ click: () => setSelectedRun(r.run_id) }}
                  pathOptions={{
                    className: `route route-d${i % 8}`, color,
                    weight: (selectedRun === r.run_id ? 3 : 0) + (r.leg === 'linehaul' ? 5 : 3),
                    opacity: dim ? 0.12 : 0.85, dashArray: r.cold ? null : '7 7', lineCap: 'round',
                  }}>
                  <Tooltip sticky>
                    <strong>{r.run_id}</strong>, {legLabel[r.leg].toLowerCase()} by {n(r.vehicle_type).toLowerCase()}<br />
                    {n(r.farm_id)} to {r.region}: {r.stops.length} stops, {r.boxes} boxes<br />
                    {num(r.km)} km, {rm(r.cost_rm)}
                  </Tooltip>
                </Polyline>
              )
            })}
            {[...customers.values()].map(c => (
              <CircleMarker key={c.customer_id} center={[c.lat, c.lon]} radius={6}
                pathOptions={{ color: '#fff', weight: 1.5, fillColor: c.on_time ? mapColors.customer : mapColors.late, fillOpacity: 1 }}>
                <Tooltip><strong>{n(c.customer_id)}</strong>: {c.boxes} boxes on {c.runs.length} run{c.runs.length > 1 ? 's' : ''}{c.on_time ? '' : ', late'}</Tooltip>
              </CircleMarker>
            ))}
            {data?.hub_candidates.map(h => {
              const used = data.hubs.find(u => u.hub_id === h.hub_id)
              return (
                <CircleMarker key={h.hub_id} center={[h.lat, h.lon]} radius={used ? 10 : 7}
                  pathOptions={{ color: used ? '#fff' : mapColors.hub, weight: 2, dashArray: used ? null : '3 3', fillColor: mapColors.hub, fillOpacity: used ? 1 : 0.12 }}>
                  <Tooltip>
                    <strong>{h.hub_name}</strong> ({h.kind})<br />
                    {used ? `Open: ${num(used.boxes_per_week)} boxes a week, ${used.utilisation_pct}% full, ${rm(used.cost_rm)} a week` : 'Candidate site, not opened'}
                  </Tooltip>
                </CircleMarker>
              )
            })}
            {data?.farms.map(f => (
              <CircleMarker key={f.farm_id} center={[f.lat, f.lon]} radius={9}
                pathOptions={{ color: '#fff', weight: 2.5, fillColor: mapColors.farm, fillOpacity: 1 }}>
                <Tooltip><strong>{f.farm_name}</strong><br />{f.farm_id}</Tooltip>
              </CircleMarker>
            ))}
            {(() => {
              const i = data?.runs.findIndex(r => r.run_id === selectedRun) ?? -1
              if (i < 0) return null
              const r = data.runs[i]
              const color = r.leg === 'linehaul' ? mapColors.hub : runPalette[i % runPalette.length]
              return <DrivingTruck key={`${planKey}-${r.run_id}`} path={r.path} color={color} seconds={Math.min(5, Math.max(2.5, r.stops.length * 0.6))} />
            })()}
          </MapContainer>
        </div>

        <div className="legend" aria-label="Map legend">
          <span><i className="dot" style={{ background: mapColors.farm }} /> Farm</span>
          <span><i className="dot" style={{ background: mapColors.customer }} /> Customer</span>
          <span><i className="dot" style={{ background: mapColors.late }} /> Late delivery</span>
          <span><i className="dot" style={{ background: mapColors.hub }} /> Hub</span>
          <span><i className="solid" /> Refrigerated</span>
          <span><i className="dash" /> Ambient</span>
          {summary && summary.deliveries_per_week > 1 && <span>Showing one delivery day of {summary.deliveries_per_week} a week</span>}
        </div>

        {data && (
          <section className="card card-flush">
            <div className="card-head"><h2>Truck runs</h2><span>Select a run to highlight it on the map</span></div>
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>Run</th><th>Leg</th><th>From</th><th>To</th><th>Vehicle</th><th>Stops</th>
                    <th className="num">Boxes</th><th className="num">km</th><th className="num">Hours</th><th className="num">Cost</th><th>Arrival</th>
                  </tr>
                </thead>
                <tbody>
                  {data.runs.map(r => (
                    <tr key={r.run_id} tabIndex={0}
                      className={`is-clickable ${selectedRun === r.run_id ? 'is-selected' : ''}`}
                      onClick={() => toggleRun(r.run_id)}
                      onKeyDown={e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); toggleRun(r.run_id) } }}>
                      <td><strong>{r.run_id}</strong></td>
                      <td>{r.leg === 'direct' ? legLabel[r.leg] : <span className="pill is-hub">{legLabel[r.leg]}</span>}</td>
                      <td>{n(r.farm_id)}</td>
                      <td>{r.region}</td>
                      <td><span className={`pill ${r.cold ? 'is-cold' : 'is-amb'}`}>{n(r.vehicle_type)}</span></td>
                      <td className="stops-cell">{r.stops.map(s => n(s.customer_id)).join(', ')}</td>
                      <td className="num">{r.boxes}</td>
                      <td className="num">{num(r.km)}</td>
                      <td className="num">{num(r.hours, 1)}</td>
                      <td className="num">{rm(r.cost_rm)}</td>
                      <td><span className={`pill ${r.on_time ? 'is-ok' : 'is-bad'}`}>{r.on_time ? 'On time' : 'Late'}</span></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        )}

        {data && data.unserved.length > 0 && (
          <section className="card">
            <h2>Orders the farms can't fully supply</h2>
            <ul className="small muted" style={{ margin: 0, paddingLeft: 18 }}>
              {data.unserved.map((u, i) => (
                <li key={i}>{n(u.customer_id)} is short {u.boxes} boxes of {n(u.sku_id)}. {u.reason}.</li>
              ))}
            </ul>
          </section>
        )}
      </section>
    </div>
  )
}

export default LiveMapDashboard
