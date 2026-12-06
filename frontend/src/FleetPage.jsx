import { Truck } from 'lucide-react'
import { useApi } from './api'
import { Page, Card, ErrorBox } from './ui'
import { optionColors, optionNames, rm } from './theme'
import { GroupedBarChart } from './charts'

function FleetPage() {
  const catalog = useApi('/api/catalog')
  const cmp = useApi('/api/compare?scenario=S0')
  const vehicles = catalog.data?.vehicles || []
  const options = cmp.data ? Object.entries(cmp.data.options) : []

  return (
    <Page icon={<Truck size={22} />} title="Fleet"
      intro="The vehicle types the planner can use, what each costs to run, and how many trips each option needs in a normal week.">
      {catalog.error && <ErrorBox title="Vehicles didn't load" message={catalog.error} onRetry={catalog.reload} />}
      <Card flush title="Vehicle types" aside="From the Vehicles sheet">
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Vehicle</th><th>Cold chain</th><th className="num">Capacity</th><th className="num">Speed</th>
                <th className="num">Diesel</th><th className="num">Per trip</th><th className="num">Maintenance</th>
                {options.map(([o]) => <th key={o} className="num" style={{ color: optionColors[o] }}>{optionNames[o]} trips</th>)}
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
      <p className="small muted">Registering individual trucks, drivers and their availability comes in a later update.</p>
    </Page>
  )
}

export default FleetPage
