import { useState } from 'react'
import { Check, TriangleAlert } from 'lucide-react'
import { num } from './theme'
import { t } from './i18n'
import { handOver, perProduct } from './handOver'

const reasons = ['Shop was closed', 'Customer refused the boxes', 'Boxes were damaged or spoiled', "Couldn't reach the place", 'Not enough time']
const returnReasons = ['Boxes were damaged or spoiled', 'Shop ordered fewer', 'Wrong product', 'Customer refused the boxes']

// Who took the boxes, or why nobody could. Opens under the stop so one tap on Delivered stays enough on a normal day.
export default function StopDetails({ id, stop, draft = {}, onDraft, onDeliver, onFail }) {
  const [reason, setReason] = useState('')
  const lines = perProduct(stop.lines)
  const { name, short, wrong } = handOver(stop, draft)
  const late = Boolean(stop.delivered) // only boxes that turn out to be sent back can still be added
  return (
    <details className="stop-details">
      <summary>{late ? t('Boxes were sent back') : t('Add who received it, or report a problem')}</summary>
      {!late && <div className="stop-details-row">
        <div className="field">
          <label htmlFor={`${id}-by`}>{t('Received by')}</label>
          <input id={`${id}-by`} className="input" maxLength={120} autoComplete="off" value={draft.name || ''} onChange={e => onDraft({ ...draft, name: e.target.value })} />
        </div>
        <button type="button" className="btn btn-sm" disabled={!name || Boolean(wrong)} onClick={() => onDeliver(name, short)}><Check size={15} aria-hidden="true" /> {t('Delivered to them')}</button>
      </div>}
      {stop.boxes > 1 && (
        <fieldset className="stop-short">
          <legend>{t('Some boxes sent back')}</legend>
          <div className="stop-short-lines">
            {lines.map(l => (
              <div key={l.sku_id} className="field">
                <label htmlFor={`${id}-${l.sku_id}`}>{t('{product}, of {n}', { product: l.name || l.sku_id, n: num(l.boxes) })}</label>
                <input id={`${id}-${l.sku_id}`} className="input" type="number" min="0" max={l.boxes} step="1" inputMode="numeric" placeholder="0" value={draft.back?.[l.sku_id] ?? ''}
                  onChange={e => onDraft({ ...draft, back: { ...draft.back, [l.sku_id]: e.target.value } })} />
              </div>
            ))}
          </div>
          <div className="stop-details-row">
            <div className="field">
              <label htmlFor={`${id}-back`}>{t('Why they came back')}</label>
              <select id={`${id}-back`} className="input" value={draft.why || ''} onChange={e => onDraft({ ...draft, why: e.target.value })}>
                <option value="">{t('Choose a reason')}</option>
                {returnReasons.map(r => <option key={r} value={r}>{t(r)}</option>)}
              </select>
            </div>
            <button type="button" className="btn btn-sm" disabled={!short} onClick={() => onDeliver(name, short)}><Check size={15} aria-hidden="true" /> {late ? t('Save') : t('Deliver the rest')}</button>
          </div>
          {wrong && <p className="small is-bad-text" role="alert" style={{ margin: '8px 0 0' }}>{wrong}</p>}
        </fieldset>
      )}
      {!late && <div className="stop-details-row">
        <div className="field">
          <label htmlFor={`${id}-why`}>{t("Couldn't deliver")}</label>
          <select id={`${id}-why`} className="input" value={reason} onChange={e => setReason(e.target.value)}>
            <option value="">{t('Choose a reason')}</option>
            {reasons.map(r => <option key={r} value={r}>{t(r)}</option>)}
          </select>
        </div>
        <button type="button" className="btn btn-sm btn-bad" disabled={!reason} onClick={() => onFail(reason)}><TriangleAlert size={15} aria-hidden="true" /> {t('Not delivered')}</button>
      </div>}
    </details>
  )
}
