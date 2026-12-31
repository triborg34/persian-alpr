import { useEffect, useMemo, useState } from 'react'
import { api, toFa } from '../api'
import BackupCard from '../components/BackupCard.jsx'

const ORDER = [
  'det_model',
  'ocr_model',
  'ort_provider',
  'torch_device',
  'service_zone',
  'zone_auto',
  'det_conf',
  'ocr_conf',
  'min_plate_px',
  'max_plates',
  'use_fallback',
  'vehicle_gate',
  'veh_conf',
  'gate_fallback',
  'refine',
  'refine_below_px',
  'use_tracker',
  'vote_min',
  'dedupe_s',
  'save_frames',
  'frame_width',
  'gate_enabled',
  'relay_ip',
  'relay_port',
  'relay_user',
  'relay_pass',
  'relay_number',
  'relay_pulse_ms',
  'gate_cooldown_s',
  'notify_whitelist',
  'notify_blacklist',
  'alarm_enabled',
  'alarm_local',
  'alarm_file',
]

const GROUPS = {
  detection: { title: 'تشخیص و خواندن', icon: '◎', hint: 'حساسیت موتور تشخیص پلاک و خواندن حروف' },
  storage: { title: 'ثبت و ذخیره‌سازی', icon: '▤', hint: 'رفتار سیستم هنگام ثبت یک تردد' },
  gate: { title: 'گیت و رله شبکه', icon: '⇥', hint: 'باز شدن راه‌بند برای پلاک‌های لیست سفید' },
  alerts: { title: 'اعلان و آژیر', icon: '🔔', hint: 'زنگ اعلان سامانه و آژیر پلاک‌های لیست سیاه' },
}

function Field({ name, spec, value, defaults, onChange, zones, ocrModels, detModels }) {
  if (spec.type === 'enum' && (name === 'ocr_model' || name === 'det_model')) {
    const models = (name === 'det_model' ? detModels : ocrModels) || []
    const active = models.find((m) => m.id === value)
    return (
      <div className="set-row">
        <div className="set-info">
          <div className="set-label">
            {spec.label}
            {String(value) !== String(defaults[name]) && <span className="set-dot" />}
          </div>
          <div className="set-help">{spec.help}</div>
          {active && (
            <div className="set-help" style={{ marginTop: 6 }}>
              <span className="tag tl">{active.repo}</span>{' '}
              {active.speed_ms && <span className="tag">{active.speed_ms} ms</span>}{' '}
              <span className="tag">{active.size_mb} MB</span>{' '}
              {active.kind === 'hezar' && (
                active.offline_ready
                  ? <span className="tag green">روی دیسک — آفلاین</span>
                  : <span className="tag amber">از اینترنت لود می‌شود</span>
              )}{' '}
              {(active.kind === 'chars' || active.source === 'local') && (
                <span className="tag green">فایل محلی models/</span>
              )}{' '}
              {active.kind === 'hezar' && !active.offline_ready && (
                <span className="muted" style={{ fontSize: 11 }}>
                  برای اجرای آفلاین: <code>python scripts/fetch_hezar.py</code>
                </span>
              )}{' '}
              <span className="muted">{active.note}</span>
            </div>
          )}
        </div>
        <div className="set-control">
          <select className="input" style={{ flex: 1 }} value={value} onChange={(e) => onChange(name, e.target.value)}>
            {models.map((m) => (
              <option key={m.id} value={m.id} disabled={!m.available}>
                {m.label}{m.available ? (m.recommended ? ' ★' : '') : ' — نصب نشده'}
              </option>
            ))}
          </select>
        </div>
      </div>
    )
  }

  if (spec.type === 'enum') {
    const labels = zones?.labels || {}
    return (
      <div className="set-row">
        <div className="set-info">
          <div className="set-label">
            {spec.label}
            {String(value) !== String(defaults[name]) && <span className="set-dot" />}
          </div>
          <div className="set-help">{spec.help}</div>
        </div>
        <div className="set-control">
          <select className="input" style={{ flex: 1 }} value={value} onChange={(e) => onChange(name, e.target.value)}>
            {(spec.options || []).map((o) => (
              <option key={o} value={o}>{labels[o] || o}</option>
            ))}
          </select>
        </div>
      </div>
    )
  }

  if (spec.type === 'str') {
    const changed = String(value ?? '') !== String(defaults[name] ?? '')
    return (
      <div className="set-row">
        <div className="set-info">
          <div className="set-label">
            {spec.label}
            {changed && <span className="set-dot" title="با پیش‌فرض متفاوت است" />}
          </div>
          <div className="set-help">{spec.help}</div>
        </div>
        <div className="set-control">
          <input
            className="input"
            style={{ flex: 1, direction: 'ltr', textAlign: 'left' }}
            type={spec.secret ? 'password' : 'text'}
            value={value ?? ''}
            spellCheck={false}
            autoComplete="off"
            placeholder={spec.secret ? '••••••' : ''}
            onChange={(e) => onChange(name, e.target.value)}
          />
        </div>
      </div>
    )
  }

  const isBool = spec.type === 'bool'
  const changed = String(value) !== String(defaults[name])
  const pct = (v) => Math.round(Number(v) * 100)

  if (isBool) {
    return (
      <div className="set-row">
        <div className="set-info">
          <div className="set-label">
            {spec.label}
            {changed && <span className="set-dot" title="با پیش‌فرض متفاوت است" />}
          </div>
          <div className="set-help">{spec.help}</div>
        </div>
        <button
          type="button"
          className={'switch' + (Number(value) ? ' on' : '')}
          onClick={() => onChange(name, Number(value) ? 0 : 1)}
          aria-pressed={!!Number(value)}
        >
          <span className="knob" />
          <span className="switch-txt">{Number(value) ? 'فعال' : 'غیرفعال'}</span>
        </button>
      </div>
    )
  }

  const unit = name.endsWith('_px') ? 'px' : name === 'dedupe_s' ? 'ثانیه' : name === 'frame_width' ? 'px' : ''
  return (
    <div className="set-row">
      <div className="set-info">
        <div className="set-label">
          {spec.label}
          {changed && <span className="set-dot" title="با پیش‌فرض متفاوت است" />}
        </div>
        <div className="set-help">{spec.help}</div>
      </div>
      <div className="set-control">
        {name === 'det_conf' || name === 'ocr_conf' ? (
          <>
            <input
              className="set-range"
              type="range"
              min={spec.min}
              max={spec.max}
              step="0.01"
              value={value}
              onChange={(e) => onChange(name, Number(e.target.value))}
            />
            <input
              className="input set-num"
              type="number"
              step="0.01"
              min={spec.min}
              max={spec.max}
              value={value}
              onChange={(e) => onChange(name, Number(e.target.value))}
            />
            <span className="set-badge">{toFa(pct(value))}٪</span>
          </>
        ) : (
          <>
            <input
              className="set-range"
              type="range"
              min={spec.min}
              max={Math.min(spec.max, name === 'dedupe_s' ? 600 : spec.max)}
              step={name === 'frame_width' ? 80 : name === 'min_plate_px' ? 5 : 1}
              value={value}
              onChange={(e) => onChange(name, Number(e.target.value))}
            />
            <input
              className="input set-num"
              type="number"
              min={spec.min}
              max={spec.max}
              value={value}
              onChange={(e) => onChange(name, Number(e.target.value))}
            />
            <span className="set-badge">{unit || 'عدد'}</span>
          </>
        )}
      </div>
    </div>
  )
}

function GateTools() {
  const [st, setSt] = useState(null)
  const [msg, setMsg] = useState('')
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)

  const load = () =>
    api
      .gateStatus()
      .then(setSt)
      .catch(() => setSt(null))

  useEffect(() => {
    load()
    const t = setInterval(load, 10000)
    return () => clearInterval(t)
  }, [])

  const test = async (manual = false) => {
    setBusy(true)
    setErr('')
    setMsg('')
    try {
      if (manual) {
        await api.openGate()
        setMsg('فرمان باز کردن گیت در صف اجرا قرار گرفت')
      } else {
        const r = await api.testGate()
        if (r.ok) setMsg(`رله جواب داد — پالس ${toFa(r.pulse_ms)} میلی‌ثانیه در ${toFa(r.ms)} میلی‌ثانیه`)
        else setErr(r.error || 'رله جواب نداد')
      }
    } catch (e) {
      setErr(e.message)
    } finally {
      setBusy(false)
      load()
    }
  }

  const state = !st ? '—' : !st.enabled ? 'غیرفعال' : st.state === 'error' ? 'خطا' : st.state === 'ok' ? 'آماده' : 'آماده'
  return (
    <div className="tools-row">
      <div className="tools-info">
        <div className="set-label">وضعیت رله</div>
        <div className="set-help">
          {st ? (
            <>
              <span className={'tag ' + (st.enabled ? (st.state === 'error' ? 'red' : 'green') : '')}>{state}</span>{' '}
              <span className="tag">کتابخانه: {st.client}</span>{' '}
              <span className="tag">باز شد: {toFa(st.opens)}</span>{' '}
              <span className="tag">ناموفق: {toFa(st.fails)}</span>
              {st.relay?.ip ? <span className="muted"> · {st.relay.ip}:{toFa(st.relay.port)} رله {toFa(st.relay.relay_number)}</span> : null}
              {st.last_open ? <span className="muted"> · آخرین: {fmtTimeFromUnix(st.last_open)}</span> : null}
              {st.last_error && <div className="err" style={{ marginTop: 6 }}>{st.last_error}</div>}
            </>
          ) : (
            <span className="muted">در حال خواندن وضعیت…</span>
          )}
        </div>
      </div>
      <div className="row" style={{ gap: 6 }}>
        <button className="btn" onClick={() => test(false)} disabled={busy}>تست رله</button>
        <button className="btn" onClick={() => test(true)} disabled={busy || !st?.enabled}>باز کردن دستی گیت</button>
      </div>
      {(msg || err) && (
        <div className="tools-full">
          {err ? <div className="err">{err}</div> : <div className="pill" style={{ color: 'var(--green)' }}>{msg}</div>}
          <div className="muted" style={{ fontSize: 11.5, marginTop: 4 }}>
            تست با تنظیمات ذخیره‌شده انجام می‌شود؛ اگر تغییری دادید اول ذخیره کنید.
          </div>
        </div>
      )}
    </div>
  )
}

function fmtTimeFromUnix(ts) {
  try {
    return new Date(ts * 1000).toLocaleTimeString('fa-IR', { hour: '2-digit', minute: '2-digit', second: '2-digit' })
  } catch {
    return '—'
  }
}

function AlertTools() {
  const [msg, setMsg] = useState('')
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)

  const fire = async (kind) => {
    setBusy(true)
    setErr('')
    setMsg('')
    try {
      const r = await api.testNotification(kind)
      setMsg(
        kind === 'blacklist'
          ? `اعلان سیاه و آژیر فرستاده شد${r.alarm_file ? '' : ' — فایل آژیر پیدا نشد!'}`
          : 'اعلان سفید فرستاده شد',
      )
    } catch (e) {
      setErr(e.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="tools-row">
      <div className="tools-info">
        <div className="set-label">آزمایش اعلان</div>
        <div className="set-help">
          یک اعلان نمونه در زنگ بالای صفحه ظاهر می‌شود تا صدا و رنگ هشدار را ببینید. هیچ ردی در تاریخچه ثبت نمی‌شود.
        </div>
      </div>
      <div className="row" style={{ gap: 6 }}>
        <button className="btn" onClick={() => fire('blacklist')} disabled={busy}>اعلان لیست سیاه + آژیر</button>
        <button className="btn" onClick={() => fire('whitelist')} disabled={busy}>اعلان لیست سفید</button>
      </div>
      {(msg || err) && (
        <div className="tools-full">
          {err ? <div className="err">{err}</div> : <div className="pill" style={{ color: 'var(--green)' }}>{msg}</div>}
        </div>
      )}
    </div>
  )
}

export default function Settings() {
  const [data, setData] = useState(null)
  const [draft, setDraft] = useState(null)
  const [saved, setSaved] = useState(null)
  const [msg, setMsg] = useState('')
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)

  const load = () =>
    api
      .settings()
      .then((d) => {
        setData(d)
        setDraft(d.values)
        setSaved(d.values)
      })
      .catch((e) => setErr(e.message))

  useEffect(() => {
    load()
  }, [])

  const dirty = useMemo(
    () => draft && saved && JSON.stringify(draft) !== JSON.stringify(saved),
    [draft, saved],
  )

  const set = (k, v) => setDraft((d) => ({ ...d, [k]: v }))

  const save = async () => {
    setBusy(true)
    setErr('')
    setMsg('')
    try {
      const r = await api.saveSettings(draft)
      setDraft(r.values)
      setSaved(r.values)
      setMsg('ذخیره شد — روی دوربین‌های در حال اجرا هم بدون ری‌استارت اعمال شد')
    } catch (e) {
      setErr(e.message)
    } finally {
      setBusy(false)
    }
  }

  const reset = async () => {
    setBusy(true)
    setErr('')
    try {
      const r = await api.resetSettings()
      setDraft(r.values)
      setSaved(r.values)
      setMsg('به مقادیر پیش‌فرض بازگشت')
    } catch (e) {
      setErr(e.message)
    } finally {
      setBusy(false)
    }
  }

  if (!draft) return <div className="card"><div className="empty">{err || 'در حال بارگذاری…'}</div></div>

  const spec = data.spec
  const defaults = data.defaults

  return (
    <>
      <div className="spread" style={{ marginBottom: 14 }}>
        <div className="row">
          <span className="pill">آستانه پلاک: {toFa(Math.round(draft.det_conf * 100))}٪</span>
          <span className="pill">آستانه حروف: {toFa(Math.round(draft.ocr_conf * 100))}٪</span>
          {dirty && <span className="tag amber">تغییرات ذخیره نشده</span>}
        </div>
        <div className="row" style={{ gap: 8 }}>
          <button className="btn" onClick={reset} disabled={busy}>بازگردانی پیش‌فرض</button>
          <button className="btn primary" onClick={save} disabled={busy || !dirty}>
            {busy ? 'در حال ذخیره…' : 'ذخیره تنظیمات'}
          </button>
        </div>
      </div>

      {err && <div className="err">{err}</div>}
      {(() => {
        const missing = ['ocr_model', 'det_model'].map((key) => {
          const list = key === 'det_model' ? data.det_models : data.ocr_models
          const m = (list || []).find((x) => x.id === draft[key])
          return m && !m.available ? { key, m } : null
        }).filter(Boolean)
        if (!missing.length) return null
        return missing.map(({ m }) => (
          <div className="err" key={m.id}>
            مدل «{m.label}» روی این سرور نصب نیست: {m.reason}. تا نصب نشدنش، موتور از مدل پیش‌فرض استفاده می‌کند.
          </div>
        ))
      })()}
      {msg && <div className="pill" style={{ marginBottom: 12, color: 'var(--green)' }}>{msg}</div>}

      {Object.entries(GROUPS).map(([g, meta]) => (
        <div className="card" key={g} style={{ marginBottom: 14 }}>
          <div className="spread" style={{ marginBottom: 6 }}>
            <div className="section-title">
              <span style={{ color: 'var(--teal)', marginInlineEnd: 8 }}>{meta.icon}</span>
              {meta.title}
            </div>
            <span className="muted" style={{ fontSize: 11.5 }}>{meta.hint}</span>
          </div>
          {ORDER.filter((k) => spec[k]?.group === g).map((k) => (
            <Field key={k} name={k} spec={spec[k]} value={draft[k]} defaults={defaults} onChange={set} zones={data.zones} ocrModels={data.ocr_models} detModels={data.det_models} />
          ))}
          {g === 'gate' && <GateTools />}
          {g === 'alerts' && <AlertTools />}
        </div>
      ))}

      <BackupCard />

      <div className="card">
        <div className="section-title" style={{ marginBottom: 10 }}>راهنمای تنظیم آستانه‌ها</div>
        <div className="hint" style={{ lineHeight: 2 }}>
          <b>آستانه تشخیص پلاک</b> پایین‌تر ← کادرهای بیشتری پذیرفته می‌شود (پلاک‌های دور و کم‌نور بیشتر
          دیده می‌شوند، اما احتمال کادر اشتباه بالا می‌رود). پیشنهاد: ۰.۳ تا ۰.۴ برای گیت، ۰.۵ برای
          تصاویر تمیز.
          <br />
          <b>آستانه خواندن حروف</b> پایین‌تر ← پلاک‌های محو هم خوانده می‌شوند، ولی ممکن است چند حرف اشتباه
          شود. اگر خطای کاراکتری زیاد دیدی، آن را ۰.۰۵ تا ۰.۱ بالا ببر.
          <br />
          <b>منطقه سرویس</b>: برای پلاک‌های ملی «پلاک ملی» را انتخاب کن. اگر دوربین در منطقه آزاد
          (مثل اروند) است، منطقه را انتخاب کن تا پلاک‌های بدون حرف (۵ رقم + کد منطقه: ۳۳ شخصی،
          ۳۴ عمومی، ۳۵ دولتی، ۳۶ شخصی ۲، ۳۷ گذر موقت) هم خوانده شوند.
          <br />
          <b>حداقل عرض پلاک</b> جلوی ثبت پلاک‌های خیلی کوچک (ماشین‌های دوردست) را می‌گیرد؛ برای دوربین
          گیت معمولاً ۴۰ تا ۸۰ پیکسل مناسب است.
          <br />
          تغییرات همان لحظه روی همه دوربین‌های فعال اعمال می‌شود و بعد از ری‌استارت هم می‌ماند.
        </div>
      </div>
    </>
  )
}
