import { useRef, useState } from 'react'
import { api, toFa } from '../api'

/**
 * Backup and restore: one JSON file with the settings, the cameras and the
 * white/black list. Detection rows are opt-in because they grow without bound.
 *
 * Restore is deliberately explicit: the file is read in the browser first, so
 * a wrong file is refused before anything is sent, and «جایگزینی کامل» asks for
 * a confirmation because it empties the current tables.
 */
export default function BackupCard() {
  const [withDetections, setWithDetections] = useState(false)
  const [mode, setMode] = useState('merge')
  const [file, setFile] = useState(null)
  const [busy, setBusy] = useState(false)
  const [msg, setMsg] = useState('')
  const [err, setErr] = useState('')
  const input = useRef(null)

  async function onRestore() {
    if (!file) return
    setErr('')
    setMsg('')
    if (mode === 'replace' && !window.confirm('همه دوربین‌ها، لیست سفید/سیاه و تنظیمات فعلی پاک و با فایل بکاپ جایگزین می‌شوند. مطمئن هستید؟')) {
      return
    }
    setBusy(true)
    try {
      const text = await file.text()
      let payload
      try {
        payload = JSON.parse(text)
      } catch {
        throw new Error('فایل JSON معتبر نیست')
      }
      if (payload?.format !== 'persian-alpr-backup') {
        throw new Error('این فایل پشتیبان مربوط به این برنامه نیست')
      }
      const r = await api.restoreBackup(payload, mode)
      const parts = [
        `تنظیمات ${toFa(r.settings)}`,
        `دوربین ${toFa(r.cameras)}`,
        `لیست ${toFa(r.watchlist)}`,
      ]
      if (r.detections) parts.push(`تردد ${toFa(r.detections)}`)
      setMsg(`بازگردانی شد: ${parts.join(' · ')}` + (r.skipped ? ` · ${toFa(r.skipped)} مورد تکراری رد شد` : ''))
      setFile(null)
      if (input.current) input.current.value = ''
    } catch (e) {
      setErr(e.message || 'بازگردانی انجام نشد')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="card" style={{ marginBottom: 14 }}>
      <div className="spread" style={{ marginBottom: 8 }}>
        <div className="section-title">
          <span style={{ color: 'var(--teal)', marginInlineEnd: 8 }}>⇅</span>
          پشتیبان‌گیری و بازگردانی
        </div>
        <span className="muted" style={{ fontSize: 11.5 }}>
          یک فایل JSON از تنظیمات، دوربین‌ها و لیست سفید/سیاه
        </span>
      </div>

      <div className="row" style={{ gap: 10, flexWrap: 'wrap', alignItems: 'center', marginBottom: 12 }}>
        <a className="btn primary sm" href={api.backupUrl(withDetections)}>
          دریافت بکاپ
        </a>
        <label className="row" style={{ gap: 6, fontSize: 12.5, cursor: 'pointer' }}>
          <input type="checkbox" checked={withDetections} onChange={(e) => setWithDetections(e.target.checked)} />
          شامل ترددها هم باشد
        </label>
        <span className="muted" style={{ fontSize: 11.5 }}>
          تصاویر ترددها در بکاپ نیستند
        </span>
      </div>

      <div style={{ borderTop: '1px solid var(--line)', paddingTop: 12 }}>
        <div className="row" style={{ gap: 10, flexWrap: 'wrap', alignItems: 'center' }}>
          <label className="btn sm" style={{ cursor: 'pointer' }}>
            انتخاب فایل بکاپ
            <input
              ref={input}
              type="file"
              accept="application/json,.json"
              style={{ display: 'none' }}
              onChange={(e) => { setFile(e.target.files?.[0] || null); setMsg(''); setErr('') }}
            />
          </label>
          <span className="muted" style={{ fontSize: 12 }}>
            {file ? file.name : 'فایلی انتخاب نشده'}
          </span>
          <select
            className="input"
            value={mode}
            onChange={(e) => setMode(e.target.value)}
            style={{ width: 200, minHeight: 30 }}
            aria-label="حالت بازگردانی"
          >
            <option value="merge">ادغام با داده‌های فعلی</option>
            <option value="replace">جایگزینی کامل</option>
          </select>
          <button className="btn sm primary" onClick={onRestore} disabled={!file || busy}>
            {busy ? 'در حال بازگردانی…' : 'بازگردانی'}
          </button>
        </div>
        <div className="hint" style={{ marginTop: 8, lineHeight: 1.9 }}>
          «ادغام» فقط موارد جدید را اضافه می‌کند و چیزی را پاک نمی‌کند. «جایگزینی کامل» ابتدا دوربین‌ها،
          لیست و تنظیمات فعلی را پاک می‌کند و بعد فایل را می‌نویسد.
        </div>
      </div>

      {msg && <div className="pill" style={{ marginTop: 10, color: 'var(--green)' }}>{msg}</div>}
      {err && <div className="err" style={{ marginTop: 10 }}>{err}</div>}
    </div>
  )
}
