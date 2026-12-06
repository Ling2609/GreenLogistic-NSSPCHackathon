import { useState } from 'react'
import { BrowserRouter as Router, Routes, Route, NavLink, useLocation } from 'react-router-dom'
import { Map, PackageSearch, Truck, SlidersHorizontal, PanelLeftClose, PanelLeftOpen } from 'lucide-react'

import LiveMapDashboard from './LiveMapDashboard'
import OrdersPage from './OrdersPage'
import SettingsPage from './SettingsPage'
import FleetPage from './FleetPage'

const links = [
  { to: '/', label: 'Dispatch plan', icon: Map },
  { to: '/orders', label: 'Orders', icon: PackageSearch },
  { to: '/fleet', label: 'Fleet', icon: Truck },
  { to: '/settings', label: 'What-if', icon: SlidersHorizontal },
]

function Logo() {
  // A leaf drawn as a route: two stops joined by a curve
  return (
    <svg width="28" height="28" viewBox="0 0 28 28" fill="none" aria-hidden="true">
      <path d="M5 23C5 12 12 5 23 5c0 11-7 18-18 18Z" fill="#e1ede4" stroke="#2f6b4f" strokeWidth="2" strokeLinejoin="round" />
      <path d="M8 20c4-4 7-7 11-11" stroke="#2f6b4f" strokeWidth="2" strokeLinecap="round" strokeDasharray="2.5 3" />
      <circle cx="8" cy="20" r="2.2" fill="#2f6b4f" />
      <circle cx="19" cy="9" r="2.2" fill="#2f6b4f" />
    </svg>
  )
}

function Sidebar() {
  const [collapsed, setCollapsed] = useState(false)
  return (
    <aside className={`sidebar ${collapsed ? 'is-collapsed' : ''}`}>
      <div className="brand">
        <div className="brand-mark"><Logo /><span className="brand-text">GreenLogistics</span></div>
        {!collapsed && (
          <button type="button" className="btn btn-icon collapse-toggle" onClick={() => setCollapsed(true)} aria-label="Collapse menu" title="Collapse menu">
            <PanelLeftClose size={18} />
          </button>
        )}
      </div>
      {collapsed && (
        <button type="button" className="btn btn-icon collapse-toggle" onClick={() => setCollapsed(false)} aria-label="Expand menu" title="Expand menu" style={{ alignSelf: 'center', marginTop: '-18px' }}>
          <PanelLeftOpen size={18} />
        </button>
      )}
      <nav className="nav" aria-label="Main">
        {links.map(({ to, label, icon: Icon }) => (
          <NavLink key={to} to={to} end className={({ isActive }) => `nav-link ${isActive ? 'is-active' : ''}`} title={collapsed ? label : undefined}>
            <Icon size={19} aria-hidden="true" />
            <span className="nav-text">{label}</span>
          </NavLink>
        ))}
      </nav>
      <div className="sidebar-foot">Farm-to-customer planner, v2</div>
    </aside>
  )
}

function Screens() {
  const location = useLocation()
  return (
    <main className="main">
      {/* Keyed by path so each page fades in when you switch */}
      <div key={location.pathname} className="page-enter" style={{ height: '100%' }}>
        <Routes location={location}>
          <Route path="/" element={<LiveMapDashboard />} />
          <Route path="/orders" element={<OrdersPage />} />
          <Route path="/fleet" element={<FleetPage />} />
          <Route path="/settings" element={<SettingsPage />} />
        </Routes>
      </div>
    </main>
  )
}

function App() {
  return (
    <Router>
      <div className="shell">
        <Sidebar />
        <Screens />
      </div>
    </Router>
  )
}

export default App
