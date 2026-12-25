import { MapContainer, TileLayer, CircleMarker, Tooltip, useMapEvents } from 'react-leaflet'
import 'leaflet/dist/leaflet.css'
import { mapColors } from './theme'

function ClickToPlace({ onPick }) {
  useMapEvents({ click: (e) => onPick(e.latlng) })
  return null
}

// A small map to click a location on. others: [{ id, name, lat, lon }] places already saved, for orientation.
export default function PlacePicker({ lat, lon, name, others = [], color = mapColors.customer, what = 'delivery point', onPick }) {
  const hasPoint = lat !== '' && lon !== '' && Number.isFinite(Number(lat)) && Number.isFinite(Number(lon))
  return (
    <div className="pick-map">
      <MapContainer center={hasPoint ? [Number(lat), Number(lon)] : [3.6, 102]} zoom={hasPoint ? 10 : 6} scrollWheelZoom={false}>
        <TileLayer
          attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> &copy; <a href="https://carto.com/attributions">CARTO</a>'
          url="https://{s}.basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}{r}.png"
        />
        <ClickToPlace onPick={p => onPick({ lat: p.lat.toFixed(5), lon: p.lng.toFixed(5) })} />
        {others.map(o => (
          <CircleMarker key={o.id} center={[o.lat, o.lon]} radius={5} pathOptions={{ color: '#fff', weight: 1.5, fillColor: color, fillOpacity: 0.8 }}>
            <Tooltip>{o.name}</Tooltip>
          </CircleMarker>
        ))}
        {hasPoint && (
          <CircleMarker center={[Number(lat), Number(lon)]} radius={9} pathOptions={{ color: '#fff', weight: 2, fillColor: mapColors.late, fillOpacity: 1 }}>
            <Tooltip permanent direction="top">{name}</Tooltip>
          </CircleMarker>
        )}
      </MapContainer>
      <p className="small muted">Click the map to drop the {what}, or type the coordinates from Google Maps (right-click a place there to copy them).</p>
    </div>
  )
}
