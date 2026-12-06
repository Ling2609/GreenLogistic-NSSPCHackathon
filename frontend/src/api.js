import { useEffect, useState } from 'react'

// One place for the API address. Set VITE_API_URL in frontend/.env to point somewhere else.
export const API_BASE = (import.meta.env.VITE_API_URL || 'http://127.0.0.1:8000').replace(/\/$/, '')

const TIMEOUT_MS = 10000

// fetch JSON from the API. Throws an Error with a readable message when the
// API is down, slow, or answers with an error.
export async function apiFetch(path, options = {}) {
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), TIMEOUT_MS)
  let response
  try {
    response = await fetch(`${API_BASE}${path}`, { ...options, signal: controller.signal })
  } catch (err) {
    if (err.name === 'AbortError') {
      throw new Error(`The routing API at ${API_BASE} took too long to answer.`, { cause: err })
    }
    throw new Error(`Can't reach the routing API at ${API_BASE}. Is the backend running (uvicorn main:app --reload)?`, { cause: err })
  } finally {
    clearTimeout(timer)
  }

  let body = null
  try {
    body = await response.json()
  } catch {
    // non-JSON answer; handled below
  }
  if (!response.ok) {
    const detail = body && body.detail
    const message = typeof detail === 'string' ? detail : `The routing API answered with error ${response.status}.`
    throw new Error(message)
  }
  return body
}

// Load one API path and keep loading/error state. Call reload() to fetch again.
export function useApi(path) {
  const [state, setState] = useState({ path: null, data: null, error: '' })
  const [reloadKey, setReloadKey] = useState(0)

  useEffect(() => {
    if (!path) return undefined
    let cancelled = false
    apiFetch(path)
      .then(data => { if (!cancelled) setState({ path, data, error: '' }) })
      .catch(err => { if (!cancelled) setState({ path, data: null, error: err.message }) })
    return () => { cancelled = true }
  }, [path, reloadKey])

  const current = state.path === path
  const reload = () => { setState({ path: null, data: null, error: '' }); setReloadKey(k => k + 1) }
  return { data: current ? state.data : null, error: current ? state.error : '', loading: !current, reload }
}
