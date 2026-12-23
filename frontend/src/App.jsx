import { useEffect, useState } from 'react'
import { BrowserRouter as Router, Routes, Route, NavLink, Navigate, useLocation } from 'react-router-dom'
import { Map, PackageSearch, Truck, SlidersHorizontal, PanelLeftClose, PanelLeftOpen, Users, LogOut, Route as RouteIcon, ClipboardList, Sprout, Warehouse, Store, KeyRound, ChartNoAxesColumn } from 'lucide-react'

import LiveMapDashboard from './LiveMapDashboard'
import OrdersPage from './OrdersPage'
import SettingsPage from './SettingsPage'
import FleetPage from './FleetPage'
import AccountsPage from './AccountsPage'
import BoardPage from './BoardPage'
import DriverPage from './DriverPage'
import LoginPage from './LoginPage'
import CustomersPage from './CustomersPage'
import SitePage from './SitePage'
import ReportsPage from './ReportsPage'
import AccountPage from './AccountPage'
import { apiFetch, getToken, setToken } from './api'
import { AuthContext, useAuth, roleNames, can } from './auth'
import { Spinner } from './ui'

// Each page and who sees it. The first page someone can see is their home.
const isRole = (...roles) => (u) => roles.includes(u.role)
const pages = [
  { to: '/', label: "Today's dispatch", short: 'Today', icon: ClipboardList, element: <BoardPage />, show: isRole('dispatcher') },
  { to: '/', label: 'My farm', short: 'Farm', icon: Sprout, element: <SitePage />, show: isRole('farm_manager') },
  { to: '/', label: 'My hub', short: 'Hub', icon: Warehouse, element: <SitePage />, show: isRole('hub_operator') },
  { to: '/', label: 'My runs', short: 'Runs', icon: RouteIcon, element: <DriverPage />, show: isRole('driver') },
  { to: '/', label: 'My orders', short: 'Orders', icon: PackageSearch, element: <OrdersPage />, show: isRole('buyer') },
  { to: '/map', label: 'Route map', short: 'Map', icon: Map, element: <LiveMapDashboard />, show: can.plan },
  { to: '/orders', label: 'Orders', icon: PackageSearch, element: <OrdersPage />, show: isRole('dispatcher', 'farm_manager', 'hub_operator') },
  { to: '/customers', label: 'Customers', short: 'Shops', icon: Store, element: <CustomersPage />, show: can.manage },
  { to: '/fleet', label: 'Fleet', icon: Truck, element: <FleetPage />, show: can.manage },
  { to: '/reports', label: 'Reports', icon: ChartNoAxesColumn, element: <ReportsPage />, show: can.manage },
  { to: '/settings', label: 'What-if', icon: SlidersHorizontal, element: <SettingsPage />, show: can.plan },
  { to: '/accounts', label: 'Accounts', short: 'People', icon: Users, element: <AccountsPage />, show: can.manage },
  { to: '/account', label: 'My account', short: 'Me', icon: KeyRound, element: <AccountPage />, show: () => true },
]
const pagesFor = (user) => pages.filter(p => p.show(user))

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
  const { user, signOut } = useAuth()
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
        {pagesFor(user).map(({ to, label, short, icon: Icon }) => (
          <NavLink key={to} to={to} end className={({ isActive }) => `nav-link ${isActive ? 'is-active' : ''}`} title={collapsed ? label : undefined}>
            <Icon size={19} aria-hidden="true" />
            <span className="nav-text">{label}</span>
            <span className="nav-short" aria-hidden="true">{short || label}</span>
          </NavLink>
        ))}
      </nav>
      <div className="sidebar-user">
        <div className="sidebar-foot">
          <strong>{user.name}</strong>
          <span>{roleNames[user.role]}</span>
        </div>
        <button type="button" className="btn btn-icon" onClick={signOut} aria-label="Sign out" title="Sign out">
          <LogOut size={18} />
        </button>
      </div>
    </aside>
  )
}

function Screens() {
  const { user } = useAuth()
  const location = useLocation()
  const mine = pagesFor(user)
  return (
    <main className="main">
      {/* Keyed by path so each page fades in when you switch */}
      <div key={location.pathname} className="page-enter" style={{ height: '100%' }}>
        <Routes location={location}>
          {mine.map(p => <Route key={p.to} path={p.to} element={p.element} />)}
          <Route path="*" element={<Navigate to={mine[0].to} replace />} />
        </Routes>
      </div>
    </main>
  )
}

function App() {
  // undefined: still checking a saved session; null: signed out
  const [user, setUser] = useState(getToken() ? undefined : null)

  useEffect(() => {
    if (user !== undefined) return
    apiFetch('/api/auth/me').then(setUser).catch(() => { setToken(null); setUser(null) })
  }, [user])

  useEffect(() => {
    const out = () => setUser(null)
    window.addEventListener('gl-signed-out', out)
    return () => window.removeEventListener('gl-signed-out', out)
  }, [])

  const signOut = () => {
    apiFetch('/api/auth/logout', { method: 'POST' }).catch(() => {})
    setToken(null)
    setUser(null)
  }

  if (user === undefined) return <div className="login"><div className="map-loading"><Spinner /> Checking your session…</div></div>
  if (user === null) return <LoginPage onSignedIn={setUser} />

  return (
    <AuthContext.Provider value={{ user, signOut }}>
      <Router>
        <div className="shell">
          <Sidebar />
          <Screens />
        </div>
      </Router>
    </AuthContext.Provider>
  )
}

export default App
