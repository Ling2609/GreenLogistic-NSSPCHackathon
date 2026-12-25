// English and Bahasa Melayu for the people who load, drive and receive. Text is looked up by its English wording, so
// a missing translation shows English instead of nothing. Dispatchers and buyers get English for now.
import { useSyncExternalStore } from 'react'
import { ms } from './ms'

const KEY = 'gl-lang'
const TRANSLATED = ['driver', 'farm_manager', 'hub_operator']
let role = null // null: nobody signed in yet
let chosen = localStorage.getItem(KEY) === 'ms' ? 'ms' : 'en'
const listeners = new Set()
const now = () => (role === null || TRANSLATED.includes(role) ? chosen : 'en')

function changed() {
  document.documentElement.lang = now()
  listeners.forEach(f => f())
}
document.documentElement.lang = now()

export const canTranslate = (r) => TRANSLATED.includes(r)
export function setLanguage(lang) {
  chosen = lang
  localStorage.setItem(KEY, lang)
  changed()
}
export function setLanguageRole(r) {
  if (r === role) return
  role = r
  changed()
}
export const useLanguage = () => useSyncExternalStore(f => { listeners.add(f); return () => listeners.delete(f) }, now)

// For dates and times; undefined leaves it to the browser
export const locale = () => (now() === 'ms' ? 'ms-MY' : undefined)

// t('{n} {n:stop|stops} left', { n: 3 }): the part with a colon picks the English singular or plural
export function t(text, values = {}) {
  const found = now() === 'ms' ? ms[text] ?? text : text
  return found.replace(/\{(\w+)(?::([^|}]*)\|([^}]*))?\}/g, (all, name, one, many) => (
    !(name in values) ? all : one === undefined ? values[name] : Number(values[name]) === 1 ? one : many))
}
