import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Wrench, Plus, Pencil, Save, Trash2 } from 'lucide-react'
import { apiFetch, jsonBody, useApi } from './api'
import { Page, Card, ErrorBox, Spinner, Notice } from './ui'
import { mapColors, money, num } from './theme'
import PlacePicker from './PlacePicker'
import ImportCard from './ImportCard'
import BackupCard from './BackupCard'

const place = [
  { key: 'state', label: 'State', max: 60, optional: true, placeholder: 'Pahang', suggest: true },
  { key: 'lat', label: 'Latitude', type: 'number', min: -90, max: 90 },
  { key: 'lon', label: 'Longitude', type: 'number', min: -180, max: 180 },
]

// What the dispatcher can keep on this page. Each list has the same form, table and API shape.
const lists = {
  farms: {
    label: 'Farms', one: 'farm', id: 'farm_id', name: 'farm_name', map: 'farm', add: true,
    fields: [{ key: 'farm_name', label: 'Farm name', max: 120, placeholder: 'Kea Farm Co-op' }, ...place],
    columns: [['State', r => r.state]],
  },
  products: {
    label: 'Products', one: 'product', id: 'sku_id', name: 'sku_name', add: true,
    fields: [
      { key: 'sku_name', label: 'Product name', max: 120, placeholder: 'Broccoli' },
      { key: 'shelf_life_cold_h', label: 'Keeps cold for (hours)', type: 'number', min: 1, max: 10000 },
      { key: 'shelf_life_ambient_h', label: 'Keeps without cooling for (hours)', type: 'number', min: 1, max: 10000 },
      { key: 'price_rm', label: 'Price a box (RM)', type: 'number', min: 0, max: 100000, optional: true },
      { key: 'cold_required', label: 'Always needs a cold truck', type: 'check' },
    ],
    columns: [['Price a box', r => (r.price_rm == null ? <span className="muted">Not set</span> : money(r.price_rm)), true], ['Keeps cold', r => `${num(r.shelf_life_cold_h)} h`, true], ['Without cooling', r => `${num(r.shelf_life_ambient_h)} h`, true],
      ['Truck', r => (Number(r.cold_required) ? <span className="pill is-cold">Refrigerated</span> : <span className="muted">Any</span>)]],
  },
  'vehicle-types': {
    label: 'Vehicle costs', one: 'vehicle type', id: 'vehicle_type_id', name: 'vehicle_name', add: false,
    fields: [
      { key: 'vehicle_name', label: 'Name', max: 120 },
      { key: 'capacity_boxes', label: 'Boxes it takes', type: 'number', min: 1, max: 100000 },
      { key: 'avg_speed_kmph', label: 'Average speed (km/h)', type: 'number', min: 1, max: 200 },
      { key: 'fuel_l_per_km', label: 'Diesel (litres per km)', type: 'number', min: 0.01, max: 10 },
      { key: 'fixed_cost_per_trip_rm', label: 'Fixed cost per trip (RM)', type: 'number', min: 0, max: 100000 },
      { key: 'maintenance_rm_per_km', label: 'Maintenance (RM per km)', type: 'number', min: 0, max: 1000 },
    ],
    columns: [['Boxes', r => num(r.capacity_boxes), true], ['Speed', r => `${num(r.avg_speed_kmph)} km/h`, true], ['Diesel', r => `${num(r.fuel_l_per_km, 3)} L/km`, true],
      ['Per trip', r => `RM ${num(r.fixed_cost_per_trip_rm, 2)}`, true], ['Maintenance', r => `RM ${num(r.maintenance_rm_per_km, 2)}/km`, true]],
  },
  hubs: {
    label: 'Hubs', one: 'hub', id: 'hub_id', name: 'hub_name', map: 'hub', add: true,
    fields: [
      { key: 'hub_name', label: 'Hub name', max: 120, placeholder: 'Ringlet collection centre' }, ...place,
      { key: 'kind', label: 'What it does', options: [['collection', 'Collects near the farms'], ['distribution', 'Distributes near customers']] },
      { key: 'capacity_boxes', label: 'Boxes it holds', type: 'number', min: 1, max: 1000000 },
      { key: 'fixed_cost_rm', label: 'Fixed cost a week (RM)', type: 'number', min: 0, max: 1000000 },
      { key: 'handling_rm_per_box', label: 'Handling per box (RM)', type: 'number', min: 0, max: 1000 },
      { key: 'dwell_h', label: 'Hours boxes wait there', type: 'number', min: 0, max: 72 },
      { key: 'cold', label: 'Has a cold room', type: 'check' },
    ],
    columns: [['State', r => r.state], ['Holds', r => num(r.capacity_boxes), true], ['Fixed a week', r => `RM ${num(r.fixed_cost_rm)}`, true]],
  },
}
const defaults = { cold: true, kind: 'collection', dwell_h: '3' }
const blank = (list) => Object.fromEntries(list.fields.map(f => [f.key, defaults[f.key] ?? (f.type === 'check' ? false : '')]))

function Field({ f, value, onChange, states }) {
  const id = `s-${f.key}`
  if (f.type === 'check') {
    return (
      <div className="field">
        <span className="field-label" aria-hidden="true">&nbsp;</span>
        <label className="check"><input type="checkbox" checked={value} onChange={e => onChange(e.target.checked)} /> {f.label}</label>
      </div>
    )
  }
  return (
    <div className="field">
      <label htmlFor={id}>{f.label}</label>
      {f.options
        ? <select id={id} className="input" value={value} onChange={e => onChange(e.target.value)}>{f.options.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
        : <input id={id} className="input" required={!f.optional} value={value} placeholder={f.placeholder} list={f.suggest ? 'known-states' : undefined} onChange={e => onChange(e.target.value)}
            {...(f.type === 'number' ? { type: 'number', step: 'any', min: f.min, max: f.max, inputMode: 'decimal' } : { maxLength: f.max })} />}
      {f.suggest && <datalist id="known-states">{states.map(s => <option key={s} value={s} />)}</datalist>}
    </div>
  )
}

// How many boxes of each product a farm can send a day
function SupplyCard({ farms }) {
  const [picked, setPicked] = useState('')
  const farm = farms.find(f => f.farm_id === picked) || farms[0]
  const products = useApi('/api/setup/products')
  const supply = useApi(farm ? `/api/farm/supply?farm_id=${encodeURIComponent(farm.farm_id)}` : null)
  const [edits, setEdits] = useState({})
  const [busy, setBusy] = useState(null)
  const [status, setStatus] = useState(null)
  if (!farm) return null
  const have = Object.fromEntries((supply.data?.products || []).map(p => [p.sku_id, p.daily_capacity_boxes]))

  const save = async (e, sku, name) => {
    e.preventDefault()
    setBusy(sku)
    setStatus(null)
    try {
      const r = await apiFetch('/api/farm/supply', jsonBody('PATCH', { farm_id: farm.farm_id, sku_id: sku, daily_capacity_boxes: Number(edits[sku]) }))
      const short = Object.values(r.already_promised).length > 0
      setStatus({ ok: !short, text: `Saved. ${farm.farm_name} can send ${num(edits[sku])} boxes of ${name} a day.${short ? ' Trucks are already planned to collect more than that: see the warning on Today\'s dispatch.' : ''}` })
      setEdits(x => { const y = { ...x }; delete y[sku]; return y })
      supply.refresh()
    } catch (err) {
      setStatus({ ok: false, text: err.message })
    } finally {
      setBusy(null)
    }
  }

  return (
    <Card title="What each farm can send a day">
      <div className="field supply-farm">
        <label htmlFor="supply-farm">Farm</label>
        <select id="supply-farm" className="input" value={farm.farm_id} onChange={e => { setPicked(e.target.value); setEdits({}); setStatus(null) }}>
          {farms.map(f => <option key={f.farm_id} value={f.farm_id}>{f.farm_name || f.farm_id}</option>)}
        </select>
      </div>
      {(supply.error || products.error) && <ErrorBox message={supply.error || products.error} onRetry={() => { supply.reload(); products.reload() }} />}
      {products.data?.length === 0 && <p className="muted">Add your products first, then say how much of each this farm can send.</p>}
      {supply.data && (
        <div className="supply-grid">
          {(products.data || []).map(p => (
            <form key={p.sku_id} className="field" onSubmit={e => save(e, p.sku_id, p.sku_name || p.sku_id)}>
              <label htmlFor={`sup-${p.sku_id}`}>{p.sku_name || p.sku_id}</label>
              <div className="supply-row">
                <input id={`sup-${p.sku_id}`} className="input" type="number" min="0" max="1000000" step="1" required inputMode="numeric"
                  value={edits[p.sku_id] ?? have[p.sku_id] ?? 0} onChange={e => setEdits({ ...edits, [p.sku_id]: e.target.value })} />
                <button type="submit" className="btn btn-quiet btn-sm" disabled={!(p.sku_id in edits) || edits[p.sku_id] === '' || busy === p.sku_id}>
                  {busy === p.sku_id ? <Spinner /> : <Save size={14} aria-hidden="true" />} Save<span className="sr-only"> {p.sku_name}</span>
                </button>
              </div>
            </form>
          ))}
        </div>
      )}
      <Notice status={status} style={{ marginTop: 14 }} />
    </Card>
  )
}

function ListEditor({ kind }) {
  const list = lists[kind]
  const rows = useApi(`/api/setup/${kind}`)
  const [form, setForm] = useState(() => blank(list))
  const [editing, setEditing] = useState(null)
  const [busy, setBusy] = useState(false)
  const [status, setStatus] = useState(null)
  const all = rows.data || rows.previous || []
  const catalog = useApi('/api/catalog')
  const states = [...new Set([...(catalog.data?.regions || []), ...all.map(r => r.state).filter(Boolean)])].sort()
  const remove = async (r) => {
    if (!window.confirm(`Remove ${r[list.name] || r[list.id]}? This can't be undone.`)) return
    setBusy(true)
    try {
      setStatus({ ok: true, text: (await apiFetch(`/api/setup/${kind}/${encodeURIComponent(r[list.id])}`, { method: 'DELETE' })).message })
      if (editing === r[list.id]) stop()
      rows.refresh()
    } catch (err) {
      setStatus({ ok: false, text: err.message })
    } finally {
      setBusy(false)
    }
  }

  const edit = (r) => {
    setEditing(r[list.id])
    setForm(Object.fromEntries(list.fields.map(f => [f.key, f.type === 'check' ? Boolean(Number(r[f.key])) : String(r[f.key] ?? '')])))
    setStatus(null)
    window.scrollTo({ top: 0, behavior: 'smooth' })
  }
  const stop = () => { setEditing(null); setForm(blank(list)) }

  const save = async (e) => {
    e.preventDefault()
    setBusy(true)
    setStatus(null)
    try {
      const body = Object.fromEntries(list.fields.map(f => [f.key, f.type === 'number' ? (f.optional && form[f.key] === '' ? null : Number(form[f.key])) : form[f.key]]))
      // Kept from the row when the form doesn't show it
      const old = editing && all.find(r => r[list.id] === editing)
      if (kind === 'products' && old) body.spoilage_rate_per_h_after_limit = old.spoilage_rate_per_h_after_limit
      const r = await apiFetch(`/api/setup/${kind}${editing ? `/${encodeURIComponent(editing)}` : ''}`, jsonBody(editing ? 'PUT' : 'POST', body))
      setStatus({ ok: true, text: `${editing ? 'Saved' : 'Added'} ${r[list.name]}.${!editing && kind === 'farms' ? ' Now set what it can send a day, below.' : ''}` })
      stop()
      rows.refresh()
    } catch (err) {
      setStatus({ ok: false, text: err.message })
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      {(list.add || editing) && (
        <Card title={editing ? `Edit ${form[list.name] || editing}` : `Add a ${list.one}`}>
          <form onSubmit={save}>
            <div className="form-grid">
              {list.fields.map(f => <Field key={f.key} f={f} states={states} value={form[f.key]} onChange={v => setForm(x => ({ ...x, [f.key]: v }))} />)}
            </div>
            {list.map && (
              <PlacePicker key={editing || 'new'} lat={form.lat} lon={form.lon} name={form[list.name] || `New ${list.one}`} color={mapColors[list.map]} what={list.one}
                others={all.filter(r => r[list.id] !== editing).map(r => ({ id: r[list.id], name: r[list.name], lat: r.lat, lon: r.lon }))}
                onPick={p => setForm(x => ({ ...x, ...p }))} />
            )}
            <div className="form-actions" style={{ marginTop: 14 }}>
              <button type="submit" className="btn" disabled={busy} aria-busy={busy}>
                {busy ? <Spinner /> : editing ? <Save size={17} aria-hidden="true" /> : <Plus size={17} aria-hidden="true" />} {editing ? 'Save changes' : `Add ${list.one}`}
              </button>
              {editing && <button type="button" className="btn btn-quiet" onClick={stop}>Cancel editing</button>}
            </div>
          </form>
        </Card>
      )}
      <Notice status={status} style={{ marginBottom: 16 }} />
      <Card flush title={`All ${list.label.toLowerCase()}`} aside={rows.data ? `${all.length}` : ''}>
        {rows.error ? <div style={{ padding: '0 22px 22px' }}><ErrorBox message={rows.error} onRetry={rows.reload} /></div> : (
          <div className="table-wrap">
            <table className="table table-cards">
              <thead><tr><th>Name</th><th>ID</th>{list.columns.map(([h, , n]) => <th key={h} className={n ? 'num' : ''}>{h}</th>)}<th><span className="sr-only">Actions</span></th></tr></thead>
              <tbody>
                {!rows.data && !rows.previous && <tr><td colSpan={9}><div className="skeleton" style={{ height: 18 }} /></td></tr>}
                {rows.data && all.length === 0 && <tr><td colSpan={9} className="muted" style={{ padding: 22 }}>None yet. Add your first one above.</td></tr>}
                {all.map(r => (
                  <tr key={r[list.id]}>
                    <td><strong>{r[list.name]}</strong></td>
                    <td className="muted" data-label="ID">{r[list.id]}</td>
                    {list.columns.map(([h, show, n]) => <td key={h} data-label={h} className={n ? 'num' : ''}>{show(r)}</td>)}
                    <td className="row-actions"><button type="button" className="btn btn-quiet btn-sm" onClick={() => edit(r)}><Pencil size={14} aria-hidden="true" /> Edit<span className="sr-only"> {r[list.name]}</span></button>
                      {list.add && <button type="button" className="btn btn-quiet btn-sm" disabled={busy} onClick={() => remove(r)}><Trash2 size={14} aria-hidden="true" /> Remove<span className="sr-only"> {r[list.name]}</span></button>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      {kind === 'farms' && <SupplyCard farms={all} />}
    </>
  )
}

function DieselCard() {
  const saved = useApi('/api/settings')
  const [price, setPrice] = useState(null)
  const [busy, setBusy] = useState(false)
  const [status, setStatus] = useState(null)
  const save = async (e) => {
    e.preventDefault()
    setBusy(true)
    setStatus(null)
    try {
      const r = await apiFetch('/api/settings', jsonBody('PUT', { fuel_price_rm: Number(price) }))
      setStatus({ ok: true, text: `Saved. Plans now use RM ${r.fuel_price_rm.toFixed(2)} a litre.` })
      setPrice(null)
      saved.refresh()
    } catch (err) {
      setStatus({ ok: false, text: err.message })
    } finally {
      setBusy(false)
    }
  }
  return (
    <Card title="Diesel price">
      {saved.error && <ErrorBox message={saved.error} onRetry={saved.reload} />}
      <form className="diesel-form" onSubmit={save}>
        <div className="field">
          <label htmlFor="diesel">RM a litre</label>
          {/* Locked until the saved price is in, or it would land in the middle of what someone is typing */}
          <input id="diesel" className="input" type="number" required disabled={!saved.data} min="0.01" max="50" step="0.01" inputMode="decimal"
            value={price ?? saved.data?.fuel_price_rm ?? ''} onChange={e => setPrice(e.target.value)} />
        </div>
        <button type="submit" className="btn" disabled={busy || price === null} aria-busy={busy}>{busy ? <Spinner /> : <Save size={17} aria-hidden="true" />} Save price</button>
      </form>
      <p className="small muted" style={{ margin: '10px 0 0' }}>Every new plan and comparison uses it. To only try out a price, use <Link to="/settings">What-if</Link>.</p>
      <Notice status={status} style={{ marginTop: 14 }} />
    </Card>
  )
}

// The co-op's name, address and bank account, as printed on delivery notes and statements
const papers = [['business_name', "Your co-op's name", 120], ['business_details', 'Address, phone and registration number', 400], ['payment_details', 'How shops pay you', 400]]
function BusinessCard() {
  const saved = useApi('/api/settings')
  const [edits, setEdits] = useState({})
  const [busy, setBusy] = useState(false)
  const [status, setStatus] = useState(null)
  const save = async (e) => {
    e.preventDefault()
    setBusy(true)
    setStatus(null)
    try {
      await apiFetch('/api/settings', jsonBody('PUT', edits))
      setStatus({ ok: true, text: 'Saved. Delivery notes and statements now show it.' })
      saved.refresh()
      setEdits({})
    } catch (err) {
      setStatus({ ok: false, text: err.message })
    } finally {
      setBusy(false)
    }
  }
  return (
    <Card title="On delivery notes and statements">
      {saved.error && <ErrorBox message={saved.error} onRetry={saved.reload} />}
      <form onSubmit={save}>
        <div className="form-grid">
          {papers.map(([key, label, max]) => {
            const props = { id: `b-${key}`, className: 'input', maxLength: max, disabled: !saved.data, value: edits[key] ?? (saved.data || saved.previous)?.[key] ?? '', onChange: e => setEdits({ ...edits, [key]: e.target.value }) }
            return <div key={key} className="field"><label htmlFor={props.id}>{label}</label>{max > 200 ? <textarea rows={3} {...props} /> : <input {...props} />}</div>
          })}
        </div>
        <div className="form-actions" style={{ marginTop: 14 }}>
          <button type="submit" className="btn" disabled={busy || !Object.keys(edits).length} aria-busy={busy}>{busy ? <Spinner /> : <Save size={17} aria-hidden="true" />} Save details</button>
          <Notice status={status} />
        </div>
      </form>
    </Card>
  )
}

// Everything the planner needs to know about the business, kept up to date here instead of in a workbook
export default function SetupPage() {
  const [kind, setKind] = useState('farms')
  const [version, setVersion] = useState(0) // a new import or a cleared start reloads the lists
  return (
    <Page icon={<Wrench size={22} />} title="Setup"
      intro="Your farms, products, costs and hubs. Customers and trucks have their own pages.">
      <div className="chips setup-tabs" role="group" aria-label="Show">
        {Object.entries(lists).map(([k, l]) => <button key={k} type="button" className="chip" aria-pressed={kind === k} onClick={() => setKind(k)}>{l.label}</button>)}
      </div>
      <ListEditor key={`${kind}-${version}`} kind={kind} />
      {kind === 'vehicle-types' && <DieselCard />}
      <BusinessCard />
      <ImportCard onImported={() => setVersion(v => v + 1)} />
      <BackupCard />
    </Page>
  )
}
