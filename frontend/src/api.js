import { useCallback, useEffect, useRef, useState } from 'react'
import { t } from './i18n'

// One place for the API address. Set VITE_API_URL in frontend/.env to point somewhere else.
export const API_BASE = (import.meta.env.VITE_API_URL || 'http://127.0.0.1:8000').replace(/\/$/, '')

// Comparing every scenario re-plans all options, and a free host is slow or may still be waking up
const TIMEOUT_MS = 120000

// The sign-in token lives in localStorage so a refresh keeps you signed in.
const TOKEN_KEY = 'gl-token'
export const getToken = () => localStorage.getItem(TOKEN_KEY)
export const setToken = (token) => (token ? localStorage.setItem(TOKEN_KEY, token) : localStorage.removeItem(TOKEN_KEY))
export const authHeaders = () => (getToken() ? { Authorization: `Bearer ${getToken()}` } : {})

// fetch JSON from the API. Throws an Error with a readable message when the
// API is down, slow, or answers with an error.
export async function apiFetch(path, { timeout = TIMEOUT_MS, ...options } = {}) {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), timeout)
  let response
  try {
    response = await fetch(`${API_BASE}${path}`, {
      ...options, headers: { ...authHeaders(), ...(options.headers || {}) }, signal: controller.signal,
    })
  } catch (err) {
    if (err.name === 'AbortError') {
      throw Object.assign(new Error(t('The server took too long to answer. Try again in a moment.'), { cause: err }), { offline: true })
    }
    // offline: nothing came back at all, so a page can keep the work and send it later
    const help = import.meta.env.DEV ? ` Is the backend running at ${API_BASE} (uvicorn main:app --reload)?` : ''
    throw Object.assign(new Error(t("Can't reach the server. Check the connection and try again.") + help, { cause: err }), { offline: true })
  } finally {
    clearTimeout(timer)
  }

  let body = null
  try {
    body = await response.json()
  } catch {
    // non-JSON answer; handled below
  }
  if (response.status === 401 && getToken()) {
    setToken(null)
    window.dispatchEvent(new Event('gl-signed-out'))
  }
  if (!response.ok) {
    const detail = body && body.detail
    const message = typeof detail === 'string' ? detail : `The server answered with error ${response.status}.`
    throw Object.assign(new Error(message), { status: response.status })
  }
  return body
}

// Load one API path and keep loading/error state. Call reload() to fetch again.
// previous is the last data that loaded for any path, so a page can keep showing it while new data loads.
export function useApi(path) {
  const [state, setState] = useState({ path: null, data: null, error: '', last: null })
  const [reloadKey, setReloadKey] = useState(0)

  useEffect(() => {
    if (!path) return undefined
    let cancelled = false
    apiFetch(path)
      .then(data => { if (!cancelled) setState({ path, data, error: '', last: data }) })
      .catch(err => { if (!cancelled) setState(s => ({ path, data: null, error: err.message, last: s.last })) })
    return () => { cancelled = true }
  }, [path, reloadKey])

  const current = state.path === path
  const reload = () => { setState(s => ({ ...s, path: null, data: null, error: '' })); setReloadKey(k => k + 1) }
  // refresh: fetch again but keep showing the current data until the answer arrives
  const refresh = useCallback(() => setReloadKey(k => k + 1), [])
  return { data: current ? state.data : null, previous: state.last, error: current ? state.error : '', loading: !current, reload, refresh }
}

// Keep a page current without a reload: refresh every so often, and when someone comes back to the tab
export function useAutoRefresh(refresh, ms = 60_000) {
  const latest = useRef(refresh)
  useEffect(() => { latest.current = refresh })
  useEffect(() => {
    const tick = () => { if (document.visibilityState === 'visible') latest.current() }
    const id = setInterval(tick, ms)
    document.addEventListener('visibilitychange', tick)
    return () => { clearInterval(id); document.removeEventListener('visibilitychange', tick) }
  }, [ms])
}

export const jsonBody = (method, body) => ({ method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) })

// Save a file from the API (it needs the sign-in header, so a plain link can't fetch it)
export async function download(path, filename) {
  let response
  try {
    response = await fetch(`${API_BASE}${path}`, { headers: authHeaders() })
  } catch (err) {
    throw new Error(t("Can't reach the server. Check the connection and try again."), { cause: err })
  }
  if (!response.ok) throw new Error(`The download failed with error ${response.status}.`)
  const url = URL.createObjectURL(await response.blob())
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  a.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
