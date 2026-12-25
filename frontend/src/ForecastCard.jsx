import { useState } from 'react'
import { useApi } from './api'
import { Card, ErrorBox } from './ui'
import { num } from './theme'
import { t } from './i18n'

function Verdict({ p }) {
  if (!p.expected) return <span className="muted">{t('No recent orders')}</span>
  if (p.days_needed == null) return <span className="pill is-bad">{t('Nobody can send this')}</span>
  if (p.days_needed > 7) return <span className="pill is-bad">{t('Not enough')}</span>
  if (p.days_needed > 5) return <span className="pill is-hub">{t('Tight')}</span>
  return <span className="pill is-ok">{t('Enough')}</span>
}

// What customers will probably order in the next 7 days. mine: a farm manager's own share.
export function ForecastCard({ mine = false }) {
  const [extra, setExtra] = useState(0)
  const { data, previous, error, reload } = useApi(`/api/forecast?extra_pct=${extra}`)
  const f = data || previous
  return (
    <Card flush title={mine ? t('What to harvest next week') : 'Expected orders, next 7 days'}>
      <div className="forecast-tools">
        <div className="field">
          <label htmlFor="fc-extra">{t('Extra for a festive week')}</label>
          <select id="fc-extra" className="input" value={extra} onChange={e => setExtra(Number(e.target.value))}>
            <option value={0}>{t('None, a normal week')}</option>
            <option value={20}>{t('20% more')}</option>
            <option value={50}>{t('50% more')}</option>
            <option value={100}>{t('Double')}</option>
          </select>
        </div>
        {f && <p className="small muted">{f.weeks_used === 0
          ? t('There are no orders yet to work from.')
          : f.weeks_used === 1 ? t('Averaged from the last week of orders. It gets better as more weeks of orders come in.')
            : t('Averaged from the last {n} weeks of orders, with the newest counting most.', { n: f.weeks_used })}
          {mine && f.weeks_used > 0 && ` ${t('Your share follows how much of each product you can send.')}`}</p>}
      </div>
      {error && <div style={{ padding: '0 22px 22px' }}><ErrorBox message={error} onRetry={reload} /></div>}
      {!f && !error && <div className="skeleton" style={{ height: 120, margin: '0 22px 22px' }} />}
      {f && (
        <div className="table-wrap">
          <table className="table table-cards">
            <thead><tr>
              <th>{t('Product')}</th>
              <th className="num">{mine ? t('Harvest about') : 'Expected boxes'}</th>
              <th className="num">{mine ? t('You can send a day') : 'Farms can send a day'}</th>
              <th>{mine ? t('Across all farms') : 'Supply'}</th>
              {!mine && <th>Ask each farm for</th>}
            </tr></thead>
            <tbody>
              {f.products.map(p => (
                <tr key={p.sku_id}>
                  <td><strong>{p.name}</strong></td>
                  <td className="num" data-label={mine ? t('Harvest about') : 'Expected boxes'}>{num(mine ? p.farms[0].boxes : p.expected)}</td>
                  <td className="num" data-label={mine ? t('You can send a day') : 'Farms can send a day'}>{num(mine ? p.farms[0].can_send_per_day : p.supply_per_day)}</td>
                  <td data-label={mine ? t('Across all farms') : 'Supply'}><div><Verdict p={p} />{p.expected > 0 && p.days_needed != null && <div className="small muted">{t('Farms need {n} of 7 days to send it', { n: num(p.days_needed, 1) })}</div>}</div></td>
                  {!mine && <td className="stops-cell" data-label="Ask each farm for">{p.farms.filter(x => x.boxes).map(x => `${x.name} ${num(x.boxes)}`).join(', ') || <span className="muted">-</span>}</td>}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Card>
  )
}
