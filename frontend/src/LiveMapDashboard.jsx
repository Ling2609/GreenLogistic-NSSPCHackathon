import { useState } from 'react'
import { MapContainer, TileLayer, CircleMarker, Polyline, Tooltip } from 'react-leaflet'
import 'leaflet/dist/leaflet.css'
import { useApi } from './api'
import { Kpi } from './ui'
import { colors, optionColors, rm, num, buttonStyle, inputStyle, th, td } from './theme'

const legLabel = { direct: 'Delivery', linehaul: 'To hub', lastmile: 'From hub' }

const runPalette = ['#FF5733', '#33FF57', '#3357FF', '#F333FF', '#FFB533', '#33E0FF', '#FF33A8', '#B5FF33']

function LiveMapDashboard() {
  const [option, setOption] = useState('B')
  const [scenario, setScenario] = useState('S0')
  const [selectedRun, setSelectedRun] = useState(null)

  const meta = useApi('/api/scenarios')
  const planReq = useApi(`/api/plan?option=${option}&scenario=${scenario}`)
  const compareReq = useApi(`/api/compare?scenario=${scenario}`)

  const data = planReq.data
  const summary = data?.summary
  const cmp = compareReq.data
  const options = meta.data ? Object.keys(meta.data.options) : ['A', 'B']
  const saving = cmp && option !== 'A' ? cmp.savings_vs_A[option] : null

  const customers = new Map()
  data?.runs.filter(r => r.leg !== 'linehaul').forEach(r => r.stops.forEach(s => {
    const c = customers.get(s.customer_id) || { ...s, boxes: 0, runs: [] }
    c.boxes += s.boxes
    c.on_time = c.on_time && s.on_time
    c.runs.push(r.run_id)
    customers.set(s.customer_id, c)
  }))

  return (
    <div style={{ display: 'flex', height: '100%', width: '100%', backgroundColor: colors.bg, color: 'white', fontFamily: 'sans-serif' }}>
      <div style={{ width: '290px', padding: '15px', backgroundColor: colors.panel, borderRight: `1px solid ${colors.border}`, display: 'flex', flexDirection: 'column', gap: '10px', overflowY: 'auto' }}>
        <div>
          <h2 style={{ color: colors.green, margin: '0 0 5px 0', fontSize: '18px' }}>Dispatch plan</h2>
          <p style={{ margin: 0, color: colors.muted, fontSize: '12px' }}>{data ? data.description : 'Pick a distribution option and scenario.'}</p>
        </div>

        <div role="group" aria-label="Distribution option" style={{ display: 'flex', gap: '6px' }}>
          {options.map(o => (
            <button key={o} type="button" aria-pressed={option === o} onClick={() => { setOption(o); setSelectedRun(null) }}
              title={meta.data?.options[o]}
              style={{ ...buttonStyle(option === o), flex: 1, backgroundColor: option === o ? optionColors[o] : '#444', color: option === o ? '#111' : 'white' }}>
              Option {o}
            </button>
          ))}
        </div>

        <label style={{ fontSize: '12px', color: colors.muted }}>
          Scenario
          <select value={scenario} onChange={e => { setScenario(e.target.value); setSelectedRun(null) }} style={{ ...inputStyle, marginTop: '4px', padding: '8px' }}>
            {(meta.data?.scenarios || [{ id: 'S0', name: 'Normal week' }]).map(s => (
              <option key={s.id} value={s.id}>{s.id}: {s.name}</option>
            ))}
          </select>
        </label>

        {summary && (
          <>
            <Kpi label="Cost per week" value={rm(summary.cost_rm)}
              hint={`${rm(summary.cost_per_box_rm)} per box${summary.hub_cost_rm ? `, incl. ${rm(summary.hub_cost_rm)} for hubs` : ''}`} accent={colors.red} />
            {option === 'C' && (
              <Kpi label="Hubs open" value={summary.hubs_open}
                hint={data.hubs.length ? data.hubs.map(h => h.hub_name).join(', ') : 'No hub saves money in this scenario, so C is the same as B.'} accent={colors.amber} />
            )}
            {saving && (
              <Kpi label="Saving vs Option A" value={rm(saving.cost_rm)}
                hint={`${num(saving.co2_kg)} kg CO2 and ${num(saving.trucks)} trucks less`} accent={colors.green} />
            )}
            <Kpi label="Truck trips per week" value={num(summary.trucks)}
              hint={Object.entries(summary.trucks_by_type).map(([k, v]) => `${v} ${k}`).join(', ')} accent={colors.blue} />
            <Kpi label="Distance and CO2" value={`${num(summary.km)} km`} hint={`${num(summary.co2_kg)} kg CO2, ${num(summary.fuel_l)} L diesel`} accent="#F333FF" />
            <Kpi label="Boxes delivered" value={num(summary.boxes)}
              hint={`${summary.on_time_pct}% of stops on time, ${num(summary.spoiled_boxes, 1)} boxes spoiled`} accent="#33FF57" />
            <Kpi label="Unserved" value={`${num(summary.unserved_boxes)} boxes`}
              hint={summary.unserved_boxes ? 'Not enough farm supply. See the list below the map.' : 'Every order is covered.'}
              accent={summary.unserved_boxes ? colors.amber : '#555'} />
          </>
        )}
      </div>

      <div style={{ flex: 1, padding: '15px', display: 'flex', flexDirection: 'column', gap: '12px', minWidth: 0, overflowY: 'auto' }}>
        <div style={{ height: '62vh', minHeight: '360px', borderRadius: '10px', overflow: 'hidden', border: `1px solid ${colors.border}`, position: 'relative', flexShrink: 0 }}>
          {!data && (
            <div role={planReq.error ? 'alert' : 'status'} style={{ position: 'absolute', inset: 0, zIndex: 1000, display: 'flex', alignItems: 'center', justifyContent: 'center', backgroundColor: 'rgba(30, 30, 47, 0.85)', padding: '20px' }}>
              {planReq.error ? (
                <div style={{ maxWidth: '420px', textAlign: 'center', backgroundColor: colors.panel, border: `1px solid ${colors.red}`, borderRadius: '10px', padding: '20px' }}>
                  <div style={{ color: '#FF8a70', fontWeight: 'bold', marginBottom: '8px' }}>Dispatch data didn't load</div>
                  <div style={{ color: '#ccc', fontSize: '13px', marginBottom: '15px' }}>{planReq.error}</div>
                  <button type="button" onClick={() => { planReq.reload(); compareReq.reload(); meta.reload() }} style={buttonStyle()}>Try again</button>
                </div>
              ) : (
                <div style={{ color: '#ccc', fontSize: '15px' }}>Planning routes…</div>
              )}
            </div>
          )}
          <MapContainer center={[3.8, 101.5]} zoom={7} style={{ height: '100%', width: '100%' }}>
            <TileLayer
              attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
              url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
            />
            {data?.runs.map((r, i) => {
              const dim = selectedRun && selectedRun !== r.run_id
              return (
                <Polyline key={r.run_id} positions={r.path} eventHandlers={{ click: () => setSelectedRun(r.run_id) }}
                  pathOptions={{ color: runPalette[i % runPalette.length], weight: (selectedRun === r.run_id ? 3 : 0) + (r.leg === 'linehaul' ? 5 : 3), opacity: dim ? 0.15 : 0.8, dashArray: r.cold ? null : '8, 8' }}>
                  <Tooltip sticky>
                    <strong>{r.run_id}</strong> ({r.vehicle_type})<br />
                    {legLabel[r.leg]}: {r.farm_id} to {r.region}, {r.stops.length} stops, {r.boxes} boxes<br />
                    {num(r.km)} km, {rm(r.cost_rm)}
                  </Tooltip>
                </Polyline>
              )
            })}
            {[...customers.values()].map(c => (
              <CircleMarker key={c.customer_id} center={[c.lat, c.lon]} radius={6}
                pathOptions={{ color: '#fff', weight: 1, fillColor: c.on_time ? '#6FA8FF' : colors.red, fillOpacity: 0.9 }}>
                <Tooltip>{c.customer_id}: {c.boxes} boxes on {c.runs.length} run(s)</Tooltip>
              </CircleMarker>
            ))}
            {data?.farms.map(f => (
              <CircleMarker key={f.farm_id} center={[f.lat, f.lon]} radius={10}
                pathOptions={{ color: '#111', weight: 2, fillColor: colors.green, fillOpacity: 1 }}>
                <Tooltip>Farm {f.farm_id}: {f.farm_name}</Tooltip>
              </CircleMarker>
            ))}
            {data?.hub_candidates.map(h => {
              const used = data.hubs.find(u => u.hub_id === h.hub_id)
              return (
                <CircleMarker key={h.hub_id} center={[h.lat, h.lon]} radius={used ? 11 : 7}
                  pathOptions={{ color: used ? '#111' : '#FFB533', weight: 2, dashArray: used ? null : '3 3', fillColor: '#FFB533', fillOpacity: used ? 1 : 0.15 }}>
                  <Tooltip>
                    {h.hub_name} ({h.kind})<br />
                    {used ? `Open: ${num(used.boxes_per_week)} boxes a week, ${used.utilisation_pct}% full, ${rm(used.cost_rm)} a week` : 'Candidate, not opened'}
                  </Tooltip>
                </CircleMarker>
              )
            })}
          </MapContainer>
        </div>

        <div style={{ color: colors.muted, fontSize: '12px' }}>
          Green dots are farms, blue dots are customers (red if late), orange dots are hubs (faded if not opened). Solid lines are refrigerated trucks, dashed lines are ambient, thick lines go to a hub. The map and table show one delivery day{summary && summary.deliveries_per_week > 1 ? ` of ${summary.deliveries_per_week} a week` : ''}. Click a route or a row to highlight it.
        </div>

        {data && (
          <div style={{ backgroundColor: colors.panel, borderRadius: '10px', border: `1px solid ${colors.border}`, overflowX: 'auto' }}>
            <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: '13px' }}>
              <thead>
                <tr>
                  {['Run', 'Leg', 'From', 'To', 'Vehicle', 'Stops', 'Boxes', 'km', 'Hours', 'Cost', 'On time'].map(h => <th key={h} style={th}>{h}</th>)}
                </tr>
              </thead>
              <tbody>
                {data.runs.map(r => (
                  <tr key={r.run_id} onClick={() => setSelectedRun(selectedRun === r.run_id ? null : r.run_id)}
                    style={{ cursor: 'pointer', backgroundColor: selectedRun === r.run_id ? '#3a3a5a' : 'transparent' }}>
                    <td style={td}>{r.run_id}</td>
                    <td style={td}>{legLabel[r.leg]}</td>
                    <td style={td}>{r.farm_id}</td>
                    <td style={td}>{r.region}</td>
                    <td style={td}>{r.vehicle_type}</td>
                    <td style={td}>{r.stops.map(s => s.customer_id).join(', ')}</td>
                    <td style={td}>{r.boxes}</td>
                    <td style={td}>{num(r.km)}</td>
                    <td style={td}>{num(r.hours, 1)}</td>
                    <td style={td}>{rm(r.cost_rm)}</td>
                    <td style={{ ...td, color: r.on_time ? colors.green : colors.red }}>{r.on_time ? 'Yes' : 'Late'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {data && data.unserved.length > 0 && (
          <div style={{ backgroundColor: colors.panel, borderRadius: '10px', border: `1px solid ${colors.amber}`, padding: '12px 15px' }}>
            <div style={{ color: colors.amber, fontWeight: 'bold', marginBottom: '6px' }}>Orders that can't be fully served</div>
            <ul style={{ margin: 0, paddingLeft: '18px', fontSize: '13px', color: '#ccc' }}>
              {data.unserved.map((u, i) => (
                <li key={i}>{u.customer_id} needs {u.boxes} more boxes of {u.sku_id}: {u.reason}</li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </div>
  )
}

export default LiveMapDashboard
