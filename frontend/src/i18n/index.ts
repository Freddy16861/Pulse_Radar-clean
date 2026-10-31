// UI language. English is the default; the choice is remembered per browser.
//
// Messages are flat `key: 'text with {vars}'` tables, one file per language
// (src/i18n/locales/<code>.js). A value may also be a function of the vars, for
// number formats word order cannot express. A key missing from a language falls
// back to English. Components call useLang() so they re-render on a switch
// without losing any page state; plain functions just call t().
//
// Text that comes from the backend (AI summaries, categories, error messages
// without a code) is data and is shown as received.

import { useSyncExternalStore } from 'react'
import en from './locales/en.js'
import zhCN from './locales/zh-CN.js'
import ja from './locales/ja.js'
import ko from './locales/ko.js'
import es from './locales/es.js'
import fr from './locales/fr.js'
import de from './locales/de.js'

// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Message = string | ((vars: any) => string)
type Vars = Record<string, string | number>

export const LANGUAGES: { code: string; name: string; messages: Record<string, Message>; dir?: 'rtl' }[] = [
  { code: 'en', name: 'English', messages: en },
  { code: 'zh-CN', name: '简体中文', messages: zhCN },
  { code: 'ja', name: '日本語', messages: ja },
  { code: 'ko', name: '한국어', messages: ko },
  { code: 'es', name: 'Español', messages: es },
  { code: 'fr', name: 'Français', messages: fr },
  { code: 'de', name: 'Deutsch', messages: de },
]

const DEFAULT_LANGUAGE = 'en'
const STORAGE_KEY = 'pulseradar.lang'
const byCode = new Map(LANGUAGES.map(l => [l.code, l]))
const listeners = new Set<() => void>()

let current = readStored()
applyDocumentLanguage()

// localStorage can be missing (node, tests) or throw (private windows); the page still works in English.
function readStored(): string {
  try {
    const stored = localStorage.getItem(STORAGE_KEY)
    return stored && byCode.has(stored) ? stored : DEFAULT_LANGUAGE
  } catch {
    return DEFAULT_LANGUAGE
  }
}

function applyDocumentLanguage() {
  if (typeof document === 'undefined') return
  document.documentElement.lang = current
  document.documentElement.dir = byCode.get(current)?.dir ?? 'ltr'
}

export const getLanguage = () => current

export function setLanguage(code: string) {
  if (code === current || !byCode.has(code)) return
  current = code
  try { localStorage.setItem(STORAGE_KEY, code) } catch { /* not remembered; still switches for this page */ }
  applyDocumentLanguage()
  for (const listener of listeners) listener()
}

export function onLanguageChange(listener: () => void) {
  listeners.add(listener)
  return () => { listeners.delete(listener) }
}

// Backend texts arrive translated a little after a language switch (translate.ts); components re-render when they do.
let translationVersion = 0
const translationListeners = new Set<() => void>()
export function notifyTranslations() {
  translationVersion++
  for (const listener of translationListeners) listener()
}
const onTranslations = (listener: () => void) => { translationListeners.add(listener); return () => { translationListeners.delete(listener) } }
export const useTranslationVersion = () => useSyncExternalStore(onTranslations, () => translationVersion)

// Re-renders the calling component when the language changes or backend texts get translated.
export function useLang() {
  useTranslationVersion()
  return useSyncExternalStore(onLanguageChange, getLanguage)
}

export function t(key: string, vars: Vars = {}): string {
  const message: Message | undefined = byCode.get(current)!.messages[key] ?? (en as Record<string, Message>)[key]
  if (message === undefined) {
    console.warn(`[i18n] missing key: ${key}`)
    return key
  }
  if (typeof message === 'function') return message(vars)
  return message.replace(/\{(\w+)\}/g, (match, name: string) => (name in vars ? String(vars[name]) : match))
}

// For ids that may or may not have a translation (codes the backend adds later).
export const tOr = (key: string, fallback: string, vars?: Vars) => (key in en ? t(key, vars) : fallback)
