import { useState } from 'react'
import { Truck, Plus, Trash2 } from 'lucide-react'
import { apiFetch, useApi } from './api'
import { Page, Card, ErrorBox, Spinner, Notice } from './ui'
import { can, useAuth } from './auth'
import { optionColors, optionNames, rm, truckStatus } from './theme'
import { GroupedBarChart } from './charts'

function TrucksCard({ vehicles }) {
  const { user } = useAuth()
  const manager = can.manage(user)
  const trucks = useApi('/api/trucks')
  const users = useApi(manager ? '/api/users' : null)
  const drivers = (users.data || []).filter(u => u.role === 'driver' && u.active)
  const driverName = Object.fromEntries((users.data || []).map(u => [u.id, u.name]))
  const [form, setForm] = useState({ truck_id: '', vehicle_type_id: '', driver_id: '' })
  const [busy, setBusy] = useState(null)
  const [status, setStatus] = useState(null)
  const typeName = Object.fromEntries(vehicles.map(v => [v.vehicle_type_id, v.vehicle_name || v.vehicle_type_id]))

  const send = async (path, method, body, key) => {
    setBusy(key)
    setStatus(null)
    try {
      await apiFetch(path, { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })
      trucks.reload()
      return true
    } catch (err) {
      setStatus({ ok: false, text: err.message })
      return false
    } finally {
      setBusy(null)
    }
  }

  const add = async (e) => {
    e.preventDefault()
    const ok = await send('/api/trucks', 'POST', { ...form, driver_id: form.driver_id ? Number(form.driver_id) : null }, 'add')
    if (ok) { setStatus({ ok: true, text: `Truck ${form.truck_id.toUpperCase()} added.` }); setForm({ truck_id: '', vehicle_type_id: '', driver_id: '' }) }
  }

  const remove = async (t) => {
    if (!window.confirm(`Remove truck ${t.truck_id} from the list?`)) return
    if (await send(`/api/trucks/${encodeURIComponent(t.truck_id)}`, 'DELETE', undefined, t.truck_id)) setStatus({ ok: true, text: `Truck ${t.truck_id} removed.` })
  }

  return (
    <Card flush title="Trucks" aside={trucks.data ? `${trucks.data.filter(t => t.status === 'AVAILABLE').length} of ${trucks.data.length} available` : null}>
      {manager && (
        <form className="form-grid" onSubmit={add} style={{ padding: '4px 22px 18px' }}>
          <div className="field"><label htmlFor="t-plate">Plate number</label><input id="t-plate" className="input" required placeholder="BKV 1234" value={form.truck_id} onChange={e => setForm({ ...form, truck_id: e.target.value })} /></div>
          <div className="field">
            <label htmlFor="t-type">Vehicle type</label>
            <select id="t-type" className="input" required value={form.vehicle_type_id} onChange={e => setForm({ ...form, vehicle_type_id: e.target.value })}>
              <option value="">Choose…</option>
              {vehicles.map(v => <option key={v.vehicle_type_id} value={v.vehicle_type_id}>{v.vehicle_name || v.vehicle_type_id}</option>)}
            </select>
          </div>
          <div className="field">
            <label htmlFor="t-driver">Regular driver</label>
            <select id="t-driver" className="input" value={form.driver_id} onChange={e => setForm({ ...form, driver_id: e.target.value })}>
              <option value="">None yet</option>
              {drivers.map(d => <option key={d.id} value={d.id}>{d.name}</option>)}
            </select>
          </div>
          <div className="form-actions" style={{ gridColumn: 'auto', alignSelf: 'end' }}>
            <button type="submit" className="btn" disabled={busy === 'add'} aria-busy={busy === 'add'}>{busy === 'add' ? <Spinner /> : <Plus size={17} aria-hidden="true" />} Add truck</button>
          </div>
          <Notice status={status} style={{ gridColumn: '1 / -1' }} />
        </form>
      )}
      <div className="table-wrap">
        <table className="table table-cards">
          <thead><tr><th>Plate</th><th>Type</th><th>Driver</th><th>Status</th>{manager && <th><span className="sr-only">Actions</span></th>}</tr></thead>
          <tbody>
            {trucks.data?.length === 0 && <tr><td colSpan={5} className="muted">No trucks yet. Add your first one above.</td></tr>}
            {trucks.data?.map(t => (
              <tr key={t.truck_id}>
                <td><strong>{t.truck_id}</strong></td>
                <td data-label="Type">{typeName[t.vehicle_type_id] || t.vehicle_type_id}</td>
                <td data-label="Driver">{manager ? (
                  <select className="input" style={{ minHeight: 34, maxWidth: 220 }} aria-label={`Driver for ${t.truck_id}`} value={t.driver_id || ''}
                    onChange={e => send(`/api/trucks/${encodeURIComponent(t.truck_id)}`, 'PATCH', { driver_id: e.target.value ? Number(e.target.value) : null }, t.truck_id)}>
                    <option value="">None</option>
                    {drivers.map(d => <option key={d.id} value={d.id}>{d.name}</option>)}
                  </select>
                ) : (driverName[t.driver_id] || (t.driver_id ? `Driver ${t.driver_id}` : <span className="muted">None</span>))}</td>
                <td data-label="Status">{manager ? (
                  <select className="input" style={{ minHeight: 34, maxWidth: 180 }} aria-label={`Status of ${t.truck_id}`} value={t.status}
                    onChange={e => send(`/api/trucks/${encodeURIComponent(t.truck_id)}`, 'PATCH', { status: e.target.value }, t.truck_id)}>
                    {Object.entries(truckStatus).map(([k, [label]]) => <option key={k} value={k}>{label}</option>)}
                  </select>
                ) : <span className={`pill ${truckStatus[t.status][1]}`}>{truckStatus[t.status][0]}</span>}</td>
                {manager && <td className="row-actions"><button type="button" className="btn btn-quiet btn-sm" disabled={busy === t.truck_id} onClick={() => remove(t)}><Trash2 size={14} aria-hidden="true" /> Remove<span className="sr-only"> {t.truck_id}</span></button></td>}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  )
}

function FleetPage() {
  const catalog = useApi('/api/catalog')
  const cmp = useApi('/api/compare?scenario=S0')
  const vehicles = catalog.data?.vehicles || []
  const options = cmp.data ? Object.entries(cmp.data.options) : []

  return (
    <Page icon={<Truck size={22} />} title="Fleet"
      intro="Your trucks, and the vehicle types the planner can use with what each costs to run.">
      {catalog.error && <ErrorBox title="Vehicles didn't load" message={catalog.error} onRetry={catalog.reload} />}
      <TrucksCard vehicles={vehicles} />
      <Card flush title="Vehicle types" aside="Change them on Setup">
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Vehicle</th><th>Cold chain</th><th className="num">Capacity</th><th className="num">Speed</th>
                <th className="num">Diesel</th><th className="num">Per trip</th><th className="num">Maintenance</th>
                {options.map(([o]) => <th key={o} className="num"><i className="dot" style={{ background: optionColors[o], marginRight: 6 }} aria-hidden="true" />{optionNames[o]} trips</th>)}
              </tr>
            </thead>
            <tbody>
              {catalog.loading && [0, 1, 2].map(i => <tr key={i}><td colSpan={7}><div className="skeleton" style={{ height: 18 }} /></td></tr>)}
              {vehicles.map(v => (
                <tr key={v.vehicle_type_id}>
                  <td><strong>{v.vehicle_name || v.vehicle_type_id}</strong><div className="small muted">{v.vehicle_type_id}</div></td>
                  <td><span className={`pill ${Number(v.cold) ? 'is-cold' : 'is-amb'}`}>{Number(v.cold) ? 'Refrigerated' : 'Ambient'}</span></td>
                  <td className="num">{v.capacity_boxes} boxes</td>
                  <td className="num">{v.avg_speed_kmph} km/h</td>
                  <td className="num">{v.fuel_l_per_km} L/km</td>
                  <td className="num">{rm(v.fixed_cost_per_trip_rm)}</td>
                  <td className="num">RM {Number(v.maintenance_rm_per_km).toFixed(2)}/km</td>
                  {options.map(([o, s]) => <td key={o} className="num">{s.trucks_by_type[v.vehicle_type_id] || 0}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
      {cmp.data && vehicles.length > 0 && (
        <Card>
          <GroupedBarChart title="Truck trips per week by vehicle type, normal week"
            series={options.map(([o]) => ({ id: o, label: optionNames[o], color: optionColors[o] }))}
            groups={vehicles.map(v => ({
              id: v.vehicle_type_id, label: v.vehicle_name || v.vehicle_type_id,
              values: Object.fromEntries(options.map(([o, s]) => [o, s.trucks_by_type[v.vehicle_type_id] || 0])),
            }))}
            tipFmt={v => `${v} trips`} height={240} />
        </Card>
      )}
    </Page>
  )
}

export default FleetPage
