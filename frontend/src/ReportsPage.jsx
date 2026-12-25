import { useState } from 'react'
import { ChartNoAxesColumn, Download, Printer } from 'lucide-react'
import { download, useApi } from './api'
import { Page, Card, ErrorBox, Spinner, Stat } from './ui'
import { GroupedBarChart } from './charts'
import { ForecastCard } from './ForecastCard'
import { num, optionColors, rm } from './theme'

const periods = [[4, 'Last 4 weeks'], [12, 'Last 12 weeks'], [52, 'Last year'], [0, 'All time']]
const weekLabel = (iso) => new Date(`${iso}T00:00`).toLocaleDateString([], { day: 'numeric', month: 'short' })
const pct = (v) => (v == null ? '-' : `${num(v, 1)}%`)

// Savings can be negative; say so in words rather than hiding a minus sign in a "saved" box
function Saving({ what, saved, base, fmt }) {
  const share = base ? Math.abs((100 * saved) / base) : 0
  return <Stat label={saved >= 0 ? `${what} saved` : `${what} extra`} value={fmt(Math.abs(saved))} tone={saved >= 0 ? 'good' : 'warn'}
    hint={`${num(share, 1)}% ${saved >= 0 ? 'less' : 'more'} than direct shipping`} />
}

function Results({ d }) {
  const t = d.totals
  const compared = d.plans_compared > 0
  return (
    <>
      <div className="board-stats">
        {compared && <Saving what="Cost" saved={d.saved.cost_rm} base={d.direct.cost_rm} fmt={rm} />}
        {compared && <Saving what="CO2" saved={d.saved.co2_kg} base={d.direct.co2_kg} fmt={v => `${num(v)} kg`} />}
        {compared && <Saving what="Distance" saved={d.saved.km} base={d.direct.km} fmt={v => `${num(v)} km`} />}
        <Stat label="Boxes delivered" value={num(t.boxes)} hint={`${num(t.plans)} ${t.plans === 1 ? 'plan' : 'plans'}, ${num(t.runs)} truck runs`} />
        <Stat label="Delivered on time" value={pct(t.on_time_pct)} hint="Within each order's hours" />
        <Stat label="Not delivered" value={num(t.failed_boxes)} hint={d.failed_reasons[0] ? `Mostly: ${d.failed_reasons[0].reason}` : 'Boxes turned away'} tone={t.failed_boxes ? 'warn' : undefined} />
        <Stat label="Cost per box" value={t.cost_per_box_rm == null ? '-' : `RM ${t.cost_per_box_rm.toFixed(2)}`} hint={`${rm(t.cost_rm)} in all`} />
      </div>
      {compared && (
        <Card>
          <div className="chart-row">
            <GroupedBarChart title="Cost each week (RM)" tipFmt={rm}
              series={[{ id: 'direct', label: 'Direct shipping', color: optionColors.A }, { id: 'ours', label: 'What we did', color: '#2f6b4f' }]}
              groups={d.by_week.slice(-8).map(w => ({ id: w.week, label: weekLabel(w.week), values: { direct: w.direct_rm, ours: w.cost_rm } }))} />
            <GroupedBarChart title="CO2 each week (kg)" tipFmt={v => `${num(v)} kg`}
              series={[{ id: 'direct', label: 'Direct shipping', color: optionColors.A }, { id: 'ours', label: 'What we did', color: '#2f6b4f' }]}
              groups={d.by_week.slice(-8).map(w => ({ id: w.week, label: weekLabel(w.week), values: { direct: w.direct_co2_kg, ours: w.co2_kg } }))} />
          </div>
          <p className="chart-note">Direct shipping is what the same orders would have cost if every farm had sent its own truck to every customer. Both sides use planned distances and the costs on the Vehicles sheet, so they are estimates, not fuel receipts.</p>
        </Card>
      )}
      <Card flush title="Customers">
        <div className="table-wrap" style={{ maxHeight: 420 }}>
          <table className="table">
            <thead><tr><th>Customer</th><th className="num">Drops</th><th className="num">Boxes</th><th className="num">On time</th><th className="num">Not delivered</th></tr></thead>
            <tbody>{d.by_customer.map(c => (
              <tr key={c.customer_id}><td><strong>{c.name}</strong></td><td className="num">{num(c.stops)}</td><td className="num">{num(c.boxes)}</td><td className="num">{pct(c.on_time_pct)}</td><td className="num">{num(c.failed_boxes)}</td></tr>
            ))}</tbody>
          </table>
        </div>
      </Card>
      <Card flush title="Farms">
        <div className="table-wrap">
          <table className="table">
            <thead><tr><th>Farm</th><th className="num">Boxes loaded</th></tr></thead>
            <tbody>{d.by_farm.map(f => <tr key={f.farm_id}><td><strong>{f.name}</strong></td><td className="num">{num(f.boxes)}</td></tr>)}</tbody>
          </table>
        </div>
      </Card>
    </>
  )
}

export default function ReportsPage() {
  const [weeks, setWeeks] = useState(4)
  const [saving, setSaving] = useState(false)
  const [error, setError] = useState('')
  const query = weeks ? `?weeks=${weeks}` : ''
  const report = useApi(`/api/reports/results${query}`)
  const d = report.data || report.previous

  const save = async () => {
    setSaving(true)
    setError('')
    try {
      await download(`/api/reports/deliveries.csv${query}`, 'greenlogistics-deliveries.csv')
    } catch (err) {
      setError(err.message)
    } finally {
      setSaving(false)
    }
  }

  return (
    <Page icon={<ChartNoAxesColumn size={22} />} title="Reports" intro="What your deliveries achieved, and what customers will probably order next.">
      <div className="report-tools no-print">
        <div className="chips" role="group" aria-label="Period">
          {periods.map(([w, label]) => <button key={w} type="button" className="chip" aria-pressed={weeks === w} onClick={() => setWeeks(w)}>{label}</button>)}
        </div>
        <div className="report-actions">
          <button type="button" className="btn btn-quiet btn-sm" disabled={saving} aria-busy={saving} onClick={save}>{saving ? <Spinner /> : <Download size={14} aria-hidden="true" />} Deliveries (CSV)</button>
          <button type="button" className="btn btn-quiet btn-sm" onClick={() => window.print()}><Printer size={14} aria-hidden="true" /> Print</button>
        </div>
      </div>
      {error && <div role="alert" className="notice is-bad" style={{ marginBottom: 16 }}>{error}</div>}
      {report.error && <ErrorBox message={report.error} onRetry={report.reload} />}
      {!d && !report.error && <div className="skeleton" style={{ height: 160, marginBottom: 20 }} />}
      {d && d.plans_open > 0 && <div className="notice is-warn" style={{ marginBottom: 16 }}>{d.plans_open} {d.plans_open === 1 ? 'plan is' : 'plans are'} still under way. {d.plans_open === 1 ? 'It counts' : 'They count'} here once every run is finished.</div>}
      {d && (d.totals.plans ? <Results d={d} /> : <Card><p className="muted" style={{ margin: 0 }}>No finished plans in this period yet. Results show up here once every truck on a plan is done.</p></Card>)}
      <ForecastCard />
    </Page>
  )
}
