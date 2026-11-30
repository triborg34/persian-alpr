import { useEffect, useState } from 'react'
import { api, toFa } from '../api'
import RegionEditor from '../components/RegionEditor.jsx'

const BLANK = { name: '', url: '', direction: 'both', fps_limit: 4, conf: 0, enabled: true, always_on: true, region: [] }

const STATUS_FA = {
  online: 'آنلاین', connecting: 'اتصال…', reconnecting: 'اتصال مجدد', offline: 'قطع',
  error: 'خطا', stopped: 'متوقف', idle: 'آماده',
}

const PRESETS = [
  { label: 'RTSP با نام کاربری', tpl: (u, p) => `rtsp://${u}:${p}@192.168.1.108:554/cam/realmonitor?channel=1&subtype=0` },
  { label: 'RTSP ساده', tpl: (u, p) => `rtsp://${u}:${p}@192.168.1.100:554/stream1` },
  { label: 'HTTP تصویر', tpl: (u, p) => `http://${u}:${p}@192.168.1.50/snapshot.jpg` },
]

export default function Cameras() {
  const [cams, setCams] = useState([])
  const [form, setForm] = useState(null)
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)

  const load = () => api.cameras().then(setCams).catch(() => {})
  useEffect(() => {
    load()
    const t = setInterval(load, 7000)
    return () => clearInterval(t)
  }, [])

  const save = async () => {
    setErr('')
    if (!form.name.trim() || !form.url.trim()) {
      setErr('نام و آدرس دوربین الزامی است')
      return
    }
    setBusy(true)
    try {
      const body = { ...form, fps_limit: Number(form.fps_limit), conf: Number(form.conf) }
      if (form.id) await api.updateCamera(form.id, body)
      else await api.addCamera(body)
      setForm(null)
      load()
    } catch (e) {
      setErr(e.message)
    } finally {
      setBusy(false)
    }
  }

  const del = async (id) => {
    if (!confirm('این دوربین و اتصال آن حذف شود؟')) return
    await api.deleteCamera(id)
    load()
  }

  return (
    <>
      <div className="spread" style={{ marginBottom: 14 }}>
        <div className="row">
          <span className="pill">{toFa(cams.length)} دوربین</span>
          <span className="pill">
            <span className="dot on" /> {toFa(cams.filter((c) => c.state?.status === 'online').length)} آنلاین
          </span>
        </div>
        <button className="btn primary" onClick={() => setForm({ ...BLANK })}>+ افزودن دوربین</button>
      </div>

      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>نام</th>
              <th>آدرس</th>
              <th>جهت</th>
              <th>FPS</th>
              <th>آستانه</th>
              <th>وضعیت</th>
              <th>ناحیه</th>
              <th>پلاک خوانده‌شده</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {cams.map((c) => (
              <tr key={c.id}>
                <td style={{ fontWeight: 700 }}>{c.name}</td>
                <td className="mono muted" style={{ maxWidth: 300, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                  {c.url}
                </td>
                <td className="muted">{c.direction === 'entry' ? 'ورودی' : c.direction === 'exit' ? 'خروجی' : 'دو طرفه'}</td>
                <td className="mono muted">{toFa(c.fps_limit)}</td>
                <td className="mono muted">{Number(c.conf) > 0 ? toFa(c.conf) : 'کلی'}</td>
                <td>
                  <span className={'tag ' + (c.state?.status === 'online' ? 'green' : c.state?.status === 'stopped' ? '' : 'amber')}>
                    {STATUS_FA[c.state?.status] || c.state?.status || '—'}
                  </span>
                </td>
                <td>
                  {Array.isArray(c.region) && c.region.length >= 3
                    ? <span className="tag green">{toFa(c.region.length)} نقطه</span>
                    : <span className="muted">کل قاب</span>}
                </td>
                <td className="mono muted">{toFa(c.state?.plates_read ?? 0)}</td>
                <td>
                  <div className="row" style={{ gap: 6 }}>
                    <button className="btn sm" onClick={() => setForm({ ...c, enabled: !!c.enabled })}>ویرایش</button>
                    <button className="btn sm danger" onClick={() => del(c.id)}>حذف</button>
                  </div>
                </td>
              </tr>
            ))}
            {cams.length === 0 && (
              <tr><td colSpan={9}><div className="empty">دوربینی ثبت نشده است</div></td></tr>
            )}
          </tbody>
        </table>
      </div>

      <div className="card" style={{ marginTop: 16 }}>
        <div className="section-title">راهنمای اتصال</div>
        <div className="hint">
          برای دوربین‌های شبکه از آدرس RTSP استفاده کنید؛ مثلاً{' '}
          <code>rtsp://admin:pass@192.168.1.108:554/cam/realmonitor?channel=1&subtype=1</code>
          <br />
          برای وبکم متصل به سرور مقدار <code>0</code> و برای فایل ویدئویی مسیر کامل فایل را وارد کنید.
          <br />
          اگر تصویر با تأخیر می‌رسد، مقدار FPS را کم کنید (۲ تا ۴ برای پردازش زنده کافی است).
        </div>
      </div>

      {form && (
        <div className="modal-bg" onClick={() => setForm(null)}>
          <div className="card modal" onClick={(e) => e.stopPropagation()}>
            <div className="spread" style={{ marginBottom: 14 }}>
              <div className="section-title">{form.id ? 'ویرایش دوربین' : 'افزودن دوربین جدید'}</div>
              <button className="btn sm" onClick={() => setForm(null)}>بستن</button>
            </div>
            {err && <div className="err">{err}</div>}
            <div className="grid" style={{ gap: 12 }}>
              <div className="field">
                <label>نام دوربین</label>
                <input className="input" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="دوربین ورودی گیت شمالی" />
              </div>
              <div className="field">
                <label>آدرس جریان (RTSP / HTTP / index / file)</label>
                <input className="input mono" dir="ltr" value={form.url} onChange={(e) => setForm({ ...form, url: e.target.value })} placeholder="rtsp://admin:pass@192.168.1.108:554/stream1" />
                <div className="row" style={{ gap: 6, marginTop: 4 }}>
                  {PRESETS.map((p) => (
                    <button key={p.label} className="btn sm" onClick={() => setForm({ ...form, url: p.tpl('user', 'pass') })}>
                      {p.label}
                    </button>
                  ))}
                </div>
              </div>
              <div className="row">
                <div className="field" style={{ flex: 1 }}>
                  <label>جهت تردد</label>
                  <select className="input" value={form.direction} onChange={(e) => setForm({ ...form, direction: e.target.value })}>
                    <option value="both">دو طرفه</option>
                    <option value="entry">ورودی</option>
                    <option value="exit">خروجی</option>
                  </select>
                </div>
                <div className="field" style={{ flex: 1 }}>
                  <label>حداکثر پردازش در ثانیه</label>
                  <input type="number" step="0.5" min="0.5" max="30" className="input" value={form.fps_limit} onChange={(e) => setForm({ ...form, fps_limit: e.target.value })} />
                </div>
                <div className="field" style={{ flex: 1 }}>
                  <label>آستانه تشخیص این دوربین</label>
                  <input type="number" step="0.05" min="0" max="0.95" className="input" value={form.conf} onChange={(e) => setForm({ ...form, conf: e.target.value })} />
                  <div className="hint">۰ = استفاده از تنظیمات کلی</div>
                </div>
              </div>
              <label className="row" style={{ gap: 8, color: 'var(--muted)' }}>
                <input type="checkbox" checked={!!form.always_on} onChange={(e) => setForm({ ...form, always_on: e.target.checked })} />
                راه‌اندازی خودکار پس از شروع سرور
              </label>
              <RegionEditor
                cameraId={form.id}
                value={form.region || []}
                onChange={(pts) => setForm({ ...form, region: pts })}
              />
              <div className="hint">
                فقط پلاک‌هایی ثبت می‌شوند که داخل این ناحیه باشند؛ بیرون ناحیه نادیده گرفته می‌شود.
                اگر ناحیه خالی بماند، کل قاب بررسی می‌شود.
              </div>
            </div>
            <div className="right" style={{ marginTop: 16 }}>
              <button className="btn" onClick={() => setForm(null)}>انصراف</button>
              <button className="btn primary" disabled={busy} onClick={save}>{busy ? 'در حال ذخیره…' : 'ذخیره'}</button>
            </div>
          </div>
        </div>
      )}
    </>
  )
}
