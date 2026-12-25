import { useState } from 'react'
import { useApi } from './api'
import { Card, ErrorBox } from './ui'
import { num } from './theme'

function Verdict({ p }) {
  if (!p.expected) return <span className="muted">No recent orders</span>
  if (p.days_needed == null) return <span className="pill is-bad">Nobody can send this</span>
  if (p.days_needed > 7) return <span className="pill is-bad">Not enough</span>
  if (p.days_needed > 5) return <span className="pill is-hub">Tight</span>
  return <span className="pill is-ok">Enough</span>
}

// What customers will probably order in the next 7 days. mine: a farm manager's own share.
export function ForecastCard({ mine = false }) {
  const [extra, setExtra] = useState(0)
  const { data, previous, error, reload } = useApi(`/api/forecast?extra_pct=${extra}`)
  const f = data || previous
  return (
    <Card flush title={mine ? 'What to harvest next week' : 'Expected orders, next 7 days'}>
      <div className="forecast-tools">
        <div className="field">
          <label htmlFor="fc-extra">Extra for a festive week</label>
          <select id="fc-extra" className="input" value={extra} onChange={e => setExtra(Number(e.target.value))}>
            <option value={0}>None, a normal week</option>
            <option value={20}>20% more</option>
            <option value={50}>50% more</option>
            <option value={100}>Double</option>
          </select>
        </div>
        {f && <p className="small muted">{f.weeks_used === 0
          ? 'There are no orders yet to work from.'
          : `Averaged from the last ${f.weeks_used === 1 ? 'week' : `${f.weeks_used} weeks`} of orders${f.weeks_used > 1 ? ', with the newest counting most' : '. It gets better as more weeks of orders come in'}.`}
          {mine && f.weeks_used > 0 && " Your share follows how much of each product you can send."}</p>}
      </div>
      {error && <div style={{ padding: '0 22px 22px' }}><ErrorBox message={error} onRetry={reload} /></div>}
      {!f && !error && <div className="skeleton" style={{ height: 120, margin: '0 22px 22px' }} />}
      {f && (
        <div className="table-wrap">
          <table className="table">
            <thead><tr>
              <th>Product</th>
              <th className="num">{mine ? 'Harvest about' : 'Expected boxes'}</th>
              <th className="num">{mine ? 'You can send a day' : 'Farms can send a day'}</th>
              <th>{mine ? 'Across all farms' : 'Supply'}</th>
              {!mine && <th>Ask each farm for</th>}
            </tr></thead>
            <tbody>
              {f.products.map(p => (
                <tr key={p.sku_id}>
                  <td><strong>{p.name}</strong></td>
                  <td className="num">{num(mine ? p.farms[0].boxes : p.expected)}</td>
                  <td className="num">{num(mine ? p.farms[0].can_send_per_day : p.supply_per_day)}</td>
                  <td><Verdict p={p} />{p.expected > 0 && p.days_needed != null && <div className="small muted">Farms need {num(p.days_needed, 1)} of 7 days to send it</div>}</td>
                  {!mine && <td className="stops-cell">{p.farms.filter(x => x.boxes).map(x => `${x.name} ${num(x.boxes)}`).join(', ') || <span className="muted">-</span>}</td>}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  )
}
