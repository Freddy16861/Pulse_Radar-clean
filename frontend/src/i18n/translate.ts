import { READ_ONLY } from '../access'
// Texts the backend writes (AI summaries, briefs, reports) are Chinese. tr() shows the text as it is until the backend has
// translated it into the UI language (POST /api/translate), then every component that called useLang() re-renders with it.
import { getLanguage, notifyTranslations } from './index'

const SOURCE_LANGUAGE = 'zh-CN'
const CJK = /[㐀-鿿]/
const POLL_MS = 3000
const GIVE_UP_MS = 60000
const BATCH = 100

type Entry = { status: 'wanted' | 'inflight' | 'failed'; at: number }
const translations = new Map<string, string>()
const entries = new Map<string, Entry>()
let timer: number | undefined

const keyOf = (lang: string, text: string) => `${lang}\0${text}`

export function tr(text: string | null | undefined): string {
  if (!text) return ''
  if (READ_ONLY) return text
  const lang = getLanguage()
  if (lang === SOURCE_LANGUAGE || !CJK.test(text)) return text
  const key = keyOf(lang, text)
  const hit = translations.get(key)
  if (hit !== undefined) return hit
  const entry = entries.get(key)
  if (!entry || (entry.status === 'failed' && Date.now() - entry.at > GIVE_UP_MS)) {
    entries.set(key, { status: 'wanted', at: Date.now() })
    schedule(150)
  }
  return text
}

function schedule(delay: number) {
  if (timer !== undefined) return
  timer = window.setTimeout(() => { timer = undefined; void flush() }, delay)
}

async function flush() {
  const lang = getLanguage()
  const wanted = [...entries].filter(([key, e]) => e.status === 'wanted' && key.startsWith(lang + '\0')).map(([key]) => key.slice(lang.length + 1)).slice(0, BATCH)
  if (!wanted.length) return
  for (const text of wanted) entries.set(keyOf(lang, text), { status: 'inflight', at: Date.now() })
  let pending = false
  try {
    const response = await fetch('/api/translate', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ lang, texts: wanted }) })
    if (!response.ok) throw new Error(String(response.status))
    const data: { translations: Record<string, string>; pending: boolean } = await response.json()
    pending = data.pending
    for (const text of wanted) {
      const done = data.translations[text]
      if (done !== undefined) { translations.set(keyOf(lang, text), done); entries.delete(keyOf(lang, text)) }
      else entries.set(keyOf(lang, text), { status: pending ? 'wanted' : 'failed', at: Date.now() })
    }
    notifyTranslations()
  } catch {
    for (const text of wanted) entries.set(keyOf(lang, text), { status: 'failed', at: Date.now() })
  }
  const more = [...entries.values()].some(e => e.status === 'wanted')
  if (more) schedule(pending ? POLL_MS : 150)
}
