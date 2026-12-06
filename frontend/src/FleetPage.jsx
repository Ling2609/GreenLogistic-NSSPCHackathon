import { Truck } from 'lucide-react'
import { useApi } from './api'
import { Page, Card, ErrorBox } from './ui'
import { colors, optionColors, rm, th, td } from './theme'

function FleetPage() {
  const catalog = useApi('/api/catalog')
  const cmp = useApi('/api/compare?scenario=S0')
  const vehicles = catalog.data?.vehicles || []
  const options = cmp.data ? Object.entries(cmp.data.options) : []

  return (
    <Page wide icon={<Truck />} title="Fleet"
      intro="Vehicle types the planner can use, with their costs, and how many trips each option needs in a normal week.">
      {catalog.error && <ErrorBox message={catalog.error} onRetry={catalog.reload} />}
      <Card style={{ padding: 0, overflowX: 'auto' }}>
        <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: '13px' }}>
          <thead>
            <tr>
              {['Vehicle', 'Cold chain', 'Capacity', 'Speed', 'Diesel', 'Fixed cost per trip', 'Maintenance'].map(h => <th key={h} style={th}>{h}</th>)}
              {options.map(([o]) => <th key={o} style={{ ...th, color: optionColors[o] }}>Option {o} trips</th>)}
            </tr>
          </thead>
          <tbody>
            {catalog.loading && <tr><td style={td} colSpan={7}>Loading vehicles…</td></tr>}
            {vehicles.map(v => (
              <tr key={v.vehicle_type_id}>
                <td style={{ ...td, fontWeight: 'bold' }}>{v.vehicle_name || v.vehicle_type_id}<div style={{ color: colors.muted, fontWeight: 'normal' }}>{v.vehicle_type_id}</div></td>
                <td style={td}>{Number(v.cold) ? 'Refrigerated' : 'Ambient'}</td>
                <td style={td}>{v.capacity_boxes} boxes</td>
                <td style={td}>{v.avg_speed_kmph} km/h</td>
                <td style={td}>{v.fuel_l_per_km} L/km</td>
                <td style={td}>{rm(v.fixed_cost_per_trip_rm)}</td>
                <td style={td}>RM {Number(v.maintenance_rm_per_km).toFixed(2)}/km</td>
                {options.map(([o, s]) => <td key={o} style={td}>{s.trucks_by_type[v.vehicle_type_id] || 0}</td>)}
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
      <p style={{ color: colors.muted, fontSize: '13px' }}>
        Vehicle types come from the Vehicles sheet of the dataset. Registering individual trucks, drivers and their availability comes in a later update.
      </p>
    </Page>
  )
}

export default FleetPage
