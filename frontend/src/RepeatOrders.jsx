import { Fragment, useState } from 'react'
import { Pause, Pencil, Play, Save, Trash2 } from 'lucide-react'
import { apiFetch, jsonBody } from './api'
import { Card, Notice } from './ui'
import { num } from './theme'
import { weekdays } from './weekdays'

// Orders that come back every week. The page passes them in, because adding one happens in its order form.
export default function RepeatOrders({ list, buyer, onStart, onChange }) {
  const [busy, setBusy] = useState(null)
  const [status, setStatus] = useState(null)
  const [edit, setEdit] = useState(null) // { id, boxes, weekdays } while one is being changed
  if (!list.length && !status) return null

  const act = async (r, init, text) => {
    setBusy(r.id)
    setStatus(null)
    onStart()
    try {
      const res = await apiFetch(`/api/repeat-orders/${r.id}`, init)
      setStatus({ ok: true, text: text || res.message })
      setEdit(null)
      onChange()
    } catch (err) {
      setStatus({ ok: false, text: err.message })
    } finally {
      setBusy(null)
    }
  }
  const what = (r) => `${num(r.boxes)} boxes of ${r.sku_name}${buyer ? '' : ` for ${r.customer_name}`}`
  const pause = (r) => act(r, jsonBody('PATCH', { active: !r.active }), r.active
    ? `Paused ${what(r)}. Orders already on the list stay.` : `${what(r)} repeats again.`)
  const save = (e, r) => {
    e.preventDefault()
    act(r, jsonBody('PATCH', { boxes: Number(edit.boxes), weekdays: edit.weekdays }),
      `Changed to ${edit.boxes} boxes of ${r.sku_name}${buyer ? '' : ` for ${r.customer_name}`}. Orders already on the list stay as they are.`)
  }
  const remove = (r) => {
    if (window.confirm(`Stop repeating ${what(r)}? Orders already on the list stay.`)) act(r, { method: 'DELETE' })
  }

  return (
    <Card flush title="Repeat orders" aside="Added 2 days ahead">
      <Notice status={status} style={{ margin: '0 22px 14px' }} />
      <div className="table-wrap">
        <table className="table table-cards">
          <thead><tr>{!buyer && <th>Customer</th>}<th>Product</th><th className="num">Boxes</th><th>Every</th><th>Status</th><th><span className="sr-only">Actions</span></th></tr></thead>
          <tbody>
            {list.map(r => (
              <Fragment key={r.id}>
              <tr>
                {!buyer && <td><strong>{r.customer_name}</strong></td>}
                <td>{r.sku_name}</td>
                <td className="num" data-label="Boxes">{num(r.boxes)}</td>
                <td data-label="Every">{r.weekdays.length === 7 ? 'Day' : r.weekdays.map(d => weekdays[d]).join(', ')}</td>
                <td data-label="Status"><span className={`pill ${r.active ? 'is-ok' : 'is-amb'}`}>{r.active ? 'Repeating' : 'Paused'}</span></td>
                <td className="row-actions">
                  <button type="button" className="btn btn-quiet btn-sm" disabled={busy === r.id} onClick={() => setEdit({ id: r.id, boxes: String(r.boxes), weekdays: r.weekdays })}><Pencil size={14} aria-hidden="true" /> Change</button>
                  <button type="button" className="btn btn-quiet btn-sm" disabled={busy === r.id} onClick={() => pause(r)}>
                    {r.active ? <Pause size={14} aria-hidden="true" /> : <Play size={14} aria-hidden="true" />} {r.active ? 'Pause' : 'Repeat again'}
                  </button>
                  <button type="button" className="btn btn-quiet btn-sm" disabled={busy === r.id} onClick={() => remove(r)}><Trash2 size={14} aria-hidden="true" /> Remove</button>
                </td>
              </tr>
              {edit?.id === r.id && <tr className="stops-row"><td colSpan={6}>
                <form className="repeat-edit" onSubmit={e => save(e, r)}>
                  <div className="field">
                    <label htmlFor="re-boxes">Boxes each time</label>
                    <input id="re-boxes" className="input" type="number" required min="1" max="100000" step="1" inputMode="numeric" value={edit.boxes} onChange={e => setEdit({ ...edit, boxes: e.target.value })} />
                  </div>
                  <div className="chips" role="group" aria-label="Repeat on">
                    {weekdays.map((name, d) => (
                      <button key={d} type="button" className="chip" aria-pressed={edit.weekdays.includes(d)}
                        onClick={() => setEdit({ ...edit, weekdays: edit.weekdays.includes(d) ? edit.weekdays.filter(x => x !== d) : [...edit.weekdays, d].sort() })}>{name}</button>
                    ))}
                  </div>
                  <button type="submit" className="btn btn-sm" disabled={busy === r.id || !edit.weekdays.length}><Save size={14} aria-hidden="true" /> Save</button>
                  <button type="button" className="btn btn-quiet btn-sm" onClick={() => setEdit(null)}>Cancel</button>
                </form>
              </td></tr>}
              </Fragment>
            ))}
          </tbody>
        </table>
      </div>
    </Card>
  )
}
