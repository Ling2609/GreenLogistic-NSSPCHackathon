import { setLanguage, useLanguage } from './i18n'

export default function LanguagePicker() {
  const lang = useLanguage()
  return (
    <div className="chips" role="group" aria-label="Language / Bahasa">
      {[['en', 'English'], ['ms', 'Bahasa Melayu']].map(([code, name]) => (
        <button key={code} type="button" lang={code} className="chip" aria-pressed={lang === code} onClick={() => setLanguage(code)}>{name}</button>
      ))}
    </div>
  )
}
