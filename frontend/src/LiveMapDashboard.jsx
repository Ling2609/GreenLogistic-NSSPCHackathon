import { useState, useEffect } from 'react'
import { MapContainer, TileLayer, Marker, Popup, Polyline, Tooltip } from 'react-leaflet'
import 'leaflet/dist/leaflet.css'
import { apiFetch } from './api'
import L from 'leaflet'
import markerIcon from 'leaflet/dist/images/marker-icon.png'
import markerShadow from 'leaflet/dist/images/marker-shadow.png'

const DefaultIcon = L.icon({
  iconUrl: markerIcon, shadowUrl: markerShadow,
  iconAnchor: [12, 41], popupAnchor: [1, -34]
})
L.Marker.prototype.options.icon = DefaultIcon

const FarmIcon = new L.Icon({
  iconUrl: 'https://raw.githubusercontent.com/pointhi/leaflet-color-markers/master/img/marker-icon-2x-green.png',
  shadowUrl: 'https://cdnjs.cloudflare.com/ajax/libs/leaflet/0.7.7/images/marker-shadow.png',
  iconSize: [25, 41], iconAnchor: [12, 41], popupAnchor: [1, -34]
});

const routeColors = ['#FF5733', '#33FF57', '#3357FF', '#F333FF', '#FFB533'];

function LiveMapDashboard() { 
  const [orders, setOrders] = useState([])
  const [routingData, setRoutingData] = useState(null)
  const [status, setStatus] = useState('loading') // 'loading' | 'ready' | 'error'
  const [error, setError] = useState('')
  const [reloadKey, setReloadKey] = useState(0)

  useEffect(() => {
    let cancelled = false
    Promise.all([apiFetch('/api/orders/pending'), apiFetch('/api/routes/optimized')])
      .then(([orderData, routeData]) => {
        if (cancelled) return
        setOrders(orderData)
        setRoutingData(routeData)
        setStatus('ready')
      })
      .catch(err => {
        if (cancelled) return
        setError(err.message)
        setStatus('error')
      })
    return () => { cancelled = true }
  }, [reloadKey])

  const retry = () => {
    setStatus('loading')
    setError('')
    setReloadKey(k => k + 1)
  }

  let totalBoxes = 0;
  let totalStops = 0;
  let totalTrucks = 0;
  let estimatedCostRM = 0;

  if (routingData) {
    totalTrucks = routingData.milk_runs.length;
    routingData.milk_runs.forEach(route => {
      totalBoxes += route.total_load;
      totalStops += route.stops;
    });
    estimatedCostRM = totalTrucks * 350; 
  }

  return (
    <div style={{ display: 'flex', height: '100%', width: '100%', backgroundColor: '#1e1e2f', color: 'white', fontFamily: 'sans-serif' }}>
      
      {/* --- LEFT COLUMN: SHRUNK SIDEBAR --- */}
      {/* Reduced width from 350px to 260px, reduced padding */}
      <div style={{ width: '260px', padding: '15px', backgroundColor: '#2a2a40', borderRight: '1px solid #444', display: 'flex', flexDirection: 'column', gap: '12px', overflowY: 'auto' }}>
        
        <div>
          <h2 style={{ color: '#A9D08E', margin: '0 0 5px 0', fontSize: '18px' }}>🥬 GreenLogistics AI</h2>
          <p style={{ margin: 0, color: '#aaa', fontSize: '12px' }}>Daily Master Dispatch Plan</p>
        </div>
        
        <hr style={{ borderColor: '#444', width: '100%', margin: '5px 0' }} />

        {/* KPI Cards: Replaced <h1> with smaller, tighter custom fonts */}
        <div style={{ backgroundColor: '#1e1e2f', padding: '12px', borderRadius: '8px', borderLeft: '4px solid #3357FF' }}>
          <div style={{ color: '#aaa', fontSize: '11px', textTransform: 'uppercase', letterSpacing: '0.5px' }}>Total Fleet Needed</div>
          <div style={{ fontSize: '22px', fontWeight: 'bold', marginTop: '4px' }}>{totalTrucks} Trucks</div>
        </div>

        <div style={{ backgroundColor: '#1e1e2f', padding: '12px', borderRadius: '8px', borderLeft: '4px solid #33FF57' }}>
          <div style={{ color: '#aaa', fontSize: '11px', textTransform: 'uppercase', letterSpacing: '0.5px' }}>Total Cargo Volume</div>
          <div style={{ fontSize: '22px', fontWeight: 'bold', marginTop: '4px' }}>{totalBoxes} Boxes</div>
        </div>

        <div style={{ backgroundColor: '#1e1e2f', padding: '12px', borderRadius: '8px', borderLeft: '4px solid #FF5733' }}>
          <div style={{ color: '#aaa', fontSize: '11px', textTransform: 'uppercase', letterSpacing: '0.5px' }}>Est. Daily Cost</div>
          <div style={{ fontSize: '22px', fontWeight: 'bold', marginTop: '4px' }}>RM {estimatedCostRM}</div>
        </div>

        <div style={{ backgroundColor: '#1e1e2f', padding: '12px', borderRadius: '8px', borderLeft: '4px solid #F333FF' }}>
          <div style={{ color: '#aaa', fontSize: '11px', textTransform: 'uppercase', letterSpacing: '0.5px' }}>Customers Served</div>
          <div style={{ fontSize: '22px', fontWeight: 'bold', marginTop: '4px' }}>{totalStops} Stops</div>
        </div>
      </div>

      {/* --- RIGHT COLUMN: THE MAP --- */}
      {/* Reduced padding around the map */}
      <div style={{ flex: 1, padding: '15px', display: 'flex', flexDirection: 'column' }}>
        <h3 style={{ margin: '0 0 10px 0', fontSize: '16px', fontWeight: 'normal', color: '#ccc' }}>Live AI Fleet Routing Monitor</h3>
        
        <div style={{ flex: 1, borderRadius: '10px', overflow: 'hidden', border: '1px solid #444', position: 'relative' }}>
          {status !== 'ready' && (
            <div role={status === 'error' ? 'alert' : 'status'} style={{ position: 'absolute', inset: 0, zIndex: 1000, display: 'flex', alignItems: 'center', justifyContent: 'center', backgroundColor: 'rgba(30, 30, 47, 0.85)', padding: '20px' }}>
              {status === 'loading' ? (
                <div style={{ color: '#ccc', fontSize: '15px' }}>Loading orders and routes…</div>
              ) : (
                <div style={{ maxWidth: '420px', textAlign: 'center', backgroundColor: '#2a2a40', border: '1px solid #FF5733', borderRadius: '10px', padding: '20px' }}>
                  <div style={{ color: '#FF8a70', fontWeight: 'bold', marginBottom: '8px' }}>Dispatch data didn't load</div>
                  <div style={{ color: '#ccc', fontSize: '13px', marginBottom: '15px' }}>{error}</div>
                  <button type="button" onClick={retry} style={{ padding: '8px 18px', backgroundColor: '#3357FF', color: 'white', border: 'none', borderRadius: '6px', cursor: 'pointer', fontWeight: 'bold' }}>Try again</button>
                </div>
              )}
            </div>
          )}
          <MapContainer center={[3.8, 101.5]} zoom={8} style={{ height: '100%', width: '100%' }}>
            
            <TileLayer
              attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
              url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
            />

            {orders.map(order => (
              <Marker key={order.customer_id} position={[order.lat, order.lon]}>
                <Popup>
                  <div style={{ color: 'black', minWidth: '120px' }}>
                    <h4 style={{ margin: '0 0 5px 0', borderBottom: '1px solid #ccc', fontSize: '14px' }}>{order.customer_id} ({order.state})</h4>
                    <p style={{ margin: '0', fontSize: '13px' }}><strong>Demand:</strong> {order.total_boxes} boxes</p>
                  </div>
                </Popup>
              </Marker>
            ))}

            {routingData && (
              <>
                <Marker position={[routingData.farm.lat, routingData.farm.lon]} icon={FarmIcon}>
                  <Popup><b>🌾 Origin: {routingData.farm.name}</b></Popup>
                </Marker>

                {routingData.milk_runs.map((route, index) => (
                  <Polyline 
                    key={route.region} 
                    positions={route.path} 
                    pathOptions={{ 
                      color: routeColors[index % routeColors.length], 
                      weight: 4,  // slightly thinner line
                      opacity: 0.8,
                      dashArray: '8, 8'
                    }} 
                  >
                    <Tooltip sticky>
                      <div style={{ fontSize: '13px' }}>
                        <strong>Route: {route.region}</strong><br/>
                        🚚 Total Load: {route.total_load} boxes<br/>
                        📍 Customers: {route.stops}
                      </div>
                    </Tooltip>
                  </Polyline>
                ))}
              </>
            )}

          </MapContainer>
        </div>
      </div>
      
    </div>
  )
}

export default LiveMapDashboard