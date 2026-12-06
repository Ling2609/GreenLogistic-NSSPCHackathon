import { useState } from 'react'
import { useApi } from './api'
import { Card, ErrorBox, Spinner } from './ui'
import { LineChart } from './charts'
import { optionColors, optionNames, rm, num } from './theme'

const params = {
  deliveries_per_week: { label: 'Deliveries per week', fmt: v => `${v}` },
  demand_mult: { label: 'Demand', fmt: v => `${Math.round(v * 100)}%` },
  fuel_price_rm: { label: 'Diesel price (RM a litre)', fmt: v => v.toFixed(2) },
  time_mult: { label: 'Travel time', fmt: v => `${Math.round(v * 100)}%` },
}

// Line charts: how each option's weekly cost and CO2 move as one setting changes.
export default function TrendsCard({ scenarioId }) {
  const [param, setParam] = useState('deliveries_per_week')
  const sweep = useApi(`/api/sweep?param=${param}&scenario=${scenarioId}`)
  const data = sweep.data
  const p = params[param]
  const opts = data ? Object.keys(data.points[0].options) : []
  const line = (metric, scale = 1) => opts.map(o => ({
    id: o, label: optionNames[o], color: optionColors[o], dash: o === 'C' ? '6 4' : undefined,
    values: data.points.map(pt => pt.options[o][metric] / scale),
  }))
  const firstHub = data?.points.find(pt => pt.hubs_opened.length)

  return (
    <Card title="How costs move">
      <div className="chart-controls">
        <div className="field">
          <label htmlFor="trend-param">Change</label>
          <select id="trend-param" className="input" value={param} onChange={e => setParam(e.target.value)}>
            {Object.entries(params).map(([k, v]) => <option key={k} value={k}>{v.label}</option>)}
          </select>
        </div>
        <span className="small muted">Starting from scenario {scenarioId}. Every point is a full re-plan of all three options.</span>
        {sweep.loading && <span className="small muted" role="status" style={{ display: 'inline-flex', gap: 8, alignItems: 'center' }}><Spinner /> Running the plans</span>}
      </div>
      {sweep.error && <ErrorBox title="The trend didn't load" message={sweep.error} onRetry={sweep.reload} />}
      {data && (
        <>
          <div className="chart-row">
            <LineChart title="Cost per week (RM)" series={line('cost_rm')} xValues={data.points.map(pt => pt.value)}
              xFmt={p.fmt} xTitle={p.label} tipFmt={rm} />
            <LineChart title="CO2 per week (tonnes)" series={line('co2_kg', 1000)} xValues={data.points.map(pt => pt.value)}
              xFmt={p.fmt} xTitle={p.label} yFmt={v => num(v, 1)} tipFmt={v => `${num(v, 1)} t`} />
          </div>
          <p className="chart-note">
            {firstHub
              ? <>Hubs start to pay once {p.label.toLowerCase()} reaches {p.fmt(firstHub.value)}: the planner opens {firstHub.hubs_opened.join(', ')}. Before that, Option C is the same as milk runs.</>
              : <>No hub saves money anywhere in this range, so Option C matches milk runs throughout.</>}
          </p>
        </>
      )}
    </Card>
  )
}
