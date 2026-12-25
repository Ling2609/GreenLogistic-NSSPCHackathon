import { useRef, useState } from 'react'
import { Download, RotateCcw } from 'lucide-react'
import { apiFetch, download, setToken, useApi } from './api'
import { Card, Notice, Spinner } from './ui'
import { dayTime } from './theme'

const stamp = () => new Date().toLocaleString('sv-SE', { timeZone: 'Asia/Kuala_Lumpur' }).slice(0, 16).replace(' ', '-').replace(':', '')

// The whole app in one file: to keep somewhere safe, or to move to another server
export default function BackupCard() {
  const settings = useApi('/api/settings')
  const input = useRef(null)
  const [busy, setBusy] = useState('')
  const [status, setStatus] = useState(null)

  const save = async () => {
    setBusy('save')
    setStatus(null)
    try {
      await download('/api/backup', `greenlogistics-${stamp()}.backup`)
      setStatus({ ok: true, text: 'Backup downloaded. Keep it somewhere private, and not only on this computer.' })
      settings.refresh()
    } catch (err) {
      setStatus({ ok: false, text: err.message })
    } finally {
      setBusy('')
    }
  }

  const restore = async (e) => {
    const file = e.target.files?.[0]
    e.target.value = ''
    if (!file) return
    const word = window.prompt(`This replaces everything here with ${file.name}: orders, plans, farms and accounts. What is here now is downloaded first. Everyone has to sign in again. Type RESTORE to go on.`)
    if (word === null) return
    setBusy('restore')
    setStatus(null)
    try {
      if (word.trim().toUpperCase() === 'RESTORE') await download('/api/backup', `greenlogistics-before-restore-${stamp()}.backup`)
      const form = new FormData()
      form.append('file', file)
      form.append('confirm', word)
      const r = await apiFetch('/api/restore', { method: 'POST', body: form })
      window.alert(r.message)
      setToken(null)
      window.dispatchEvent(new Event('gl-signed-out'))
    } catch (err) {
      setStatus({ ok: false, text: err.message })
      setBusy('')
    }
  }

  const s = settings.data
  return (
    <Card title="Backup">
      <p className="muted small" style={{ marginTop: -6 }}>
        {s && (s.last_backup_at ? <>Last downloaded <strong>{dayTime(s.last_backup_at)}</strong>. </> : 'Never downloaded yet. ')}
        {s?.nightly_backups && 'The server also saves one every night. '}
        The file holds everything, including names and email addresses, so keep it private.
      </p>
      <div className="form-actions">
        <button type="button" className="btn" disabled={Boolean(busy)} aria-busy={busy === 'save'} onClick={save}>
          {busy === 'save' ? <Spinner /> : <Download size={17} aria-hidden="true" />} Download backup
        </button>
        <input ref={input} type="file" accept=".backup" hidden id="restore-file" onChange={restore} />
        <button type="button" className="btn btn-quiet" disabled={Boolean(busy)} aria-busy={busy === 'restore'} onClick={() => input.current?.click()}>
          {busy === 'restore' ? <Spinner /> : <RotateCcw size={17} aria-hidden="true" />} Restore a backup
        </button>
        <Notice status={status} />
      </div>
    </Card>
  )
}
