import { LANGUAGES, getLanguage, setLanguage, t, useLang } from './index'

export function LanguageSelect() {
  useLang()
  return <select className="lang-select" aria-label={t('lang.label')} title={t('lang.label')} value={getLanguage()} onChange={e => setLanguage(e.target.value)}>
    {LANGUAGES.map(l => <option key={l.code} value={l.code}>{l.name}</option>)}
  </select>
}
