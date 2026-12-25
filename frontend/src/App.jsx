import { useEffect, useState } from 'react'
import { BrowserRouter as Router, Routes, Route, NavLink, Navigate, useLocation } from 'react-router-dom'
import { Map, PackageSearch, Truck, SlidersHorizontal, PanelLeftClose, PanelLeftOpen, Users, LogOut, Route as RouteIcon, ClipboardList, Sprout, Warehouse, Store, KeyRound, ChartNoAxesColumn, Wrench, Ellipsis, ReceiptText } from 'lucide-react'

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
import SetupPage from './SetupPage'
import StatementsPage from './StatementsPage'
import DeliveryNotesPage from './DeliveryNotesPage'
import AccountPage from './AccountPage'
import { apiFetch, getToken, setToken } from './api'
import { readQueue } from './driverQueue'
import { AuthContext, useAuth, roleNames, can } from './auth'
import { Spinner } from './ui'
import { setLanguageRole, t, useLanguage } from './i18n'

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
  { to: '/setup', label: 'Setup', icon: Wrench, element: <SetupPage />, show: can.manage },
  { to: '/reports', label: 'Reports', icon: ChartNoAxesColumn, element: <ReportsPage />, show: can.manage },
  { to: '/statements', label: 'Statements', short: 'Bills', icon: ReceiptText, element: <StatementsPage />, show: can.manage },
  { to: '/statements', label: 'My statement', short: 'Statement', icon: ReceiptText, element: <StatementsPage />, show: isRole('buyer') },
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
  // A phone fits four pages in the bar; the rest open from More
  const [more, setMore] = useState(false)
  const { pathname } = useLocation()
  const all = pagesFor(user)
  const main = all.length > 5 ? all.slice(0, 4) : all
  const rest = all.slice(main.length)
  const link = ({ to, label, short, icon: Icon }) => (
    <NavLink key={to} to={to} end aria-label={t(label)} onClick={() => setMore(false)} className={({ isActive }) => `nav-link ${isActive ? 'is-active' : ''}`} title={collapsed ? t(label) : undefined}>
      <Icon size={19} aria-hidden="true" />
      <span className="nav-text">{t(label)}</span>
      <span className="nav-short" aria-hidden="true">{t(short || label)}</span>
    </NavLink>
  )
  useEffect(() => {
    if (!more) return undefined
    const close = (e) => { if (e.key === 'Escape') setMore(false) }
    window.addEventListener('keydown', close)
    return () => window.removeEventListener('keydown', close)
  }, [more])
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
      <nav className="nav" aria-label={t('Main')}>
        {main.map(link)}
        {rest.length > 0 && <>
          <button type="button" className={`nav-link nav-more ${rest.some(p => p.to === pathname) ? 'is-active' : ''}`} aria-expanded={more} aria-controls="nav-rest" onClick={() => setMore(!more)}>
            <Ellipsis size={19} aria-hidden="true" /> {t('More')}
          </button>
          <div id="nav-rest" className={`nav-rest ${more ? 'is-open' : ''}`}>{rest.map(link)}</div>
        </>}
      </nav>
      <div className="sidebar-user">
        <div className="sidebar-foot">
          <strong>{user.name}</strong>
          <span>{t(roleNames[user.role])}</span>
        </div>
        <button type="button" className="btn btn-icon" onClick={signOut} aria-label={t('Sign out')} title={t('Sign out')}>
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
          {can.manage(user) && <Route path="/delivery-notes/:plan" element={<DeliveryNotesPage />} />}
          <Route path="*" element={<Navigate to={mine[0].to} replace />} />
        </Routes>
      </div>
    </main>
  )
}

// Who was signed in last, so the app opens without signal. The server still checks every request.
const USER_KEY = 'gl-user'
const savedUser = () => {
  try {
    return JSON.parse(localStorage.getItem(USER_KEY))
  } catch {
    return null
  }
}

function App() {
  const lang = useLanguage() // a new language draws every page again
  // undefined: still checking a saved session; null: signed out. Someone known starts at once, before the server answers
  const [user, setUser] = useState(() => (getToken() ? savedUser() || undefined : null))
  const [ended, setEnded] = useState(null) // the user whose session just ran out

  useEffect(() => {
    if (!getToken()) return
    apiFetch('/api/auth/me').then(me => setUser(old => (JSON.stringify(old) === JSON.stringify(me) ? old : me))).catch(err => {
      if (err.status === 401 || savedUser()) return // signed out below, or no answer: that isn't a reason to sign out
      setToken(null)
      setUser(null)
    })
  }, [])
  useEffect(() => { setLanguageRole(user ? user.role : null) }, [user])
  useEffect(() => {
    if (user) localStorage.setItem(USER_KEY, JSON.stringify(user))
    else if (user === null) localStorage.removeItem(USER_KEY)
  }, [user])

  useEffect(() => {
    const out = () => { setEnded(savedUser()); setUser(null) }
    window.addEventListener('gl-signed-out', out)
    return () => window.removeEventListener('gl-signed-out', out)
  }, [])

  const signOut = () => {
    const unsent = readQueue(user.id).length
    if (unsent && !window.confirm(t("{n} {n:delivery update hasn't|delivery updates haven't} been sent yet. They stay on this phone and are sent the next time you sign in here. Sign out anyway?", { n: unsent }))) return
    apiFetch('/api/auth/logout', { method: 'POST' }).catch(() => {})
    setToken(null)
    setEnded(null)
    setUser(null)
  }

  if (user === undefined) return <div className="login"><div className="map-loading"><Spinner /> {t('Checking your session…')}</div></div>
  if (user === null) return <LoginPage ended={ended} onSignedIn={u => { setEnded(null); setUser(u) }} />

  return (
    <AuthContext.Provider value={{ user, signOut }}>
      <Router>
        <div className="shell" key={lang}>
          <Sidebar />
          <Screens />
        </div>
      </Router>
    </AuthContext.Provider>
  )
}

export default App
