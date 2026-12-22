import { useEffect, useState } from 'react'
import { api, toFa } from '../api'
import PlateInput from '../components/PlateInput.jsx'

const BLANK = {
  plate: '', first_name: '', family: '', vehicle: '', list_type: 'whitelist', note: '',
}

const VEHICLES = ['سواری', 'وانت', 'کامیون', 'کامیونت', 'اتوبوس', 'مینی‌بوس', 'موتورسیکلت', 'تاکسی', 'ون', 'سایر']

export default function Watchlist() {
  const [items, setItems] = useState([])
  const [letters, setLetters] = useState([])
  const [form, setForm] = useState(null)   // null = modal closed
  const [err, setErr] = useState('')
  const [msg, setMsg] = useState('')
  const [busy, setBusy] = useState(false)

  const load = () => api.watchlist().then(setItems).catch(() => {})
  useEffect(() => {
    load()
    api.plateData().then((d) => setLetters(d.letters_detail || (d.letters || []).map((l) => ({ letter: l, label: '' })))).catch(() => {})
  }, [])

  const open = () => { setForm({ ...BLANK }); setErr(''); setMsg('') }
  const close = () => setForm(null)

  /** Edit an existing row: same modal, prefilled, saved with PUT. */
  const edit = (w) => {
    setErr('')
    setMsg('')
    setForm({
      id: w.id,
      plate: w.plate || '',
      first_name: w.first_name || '',
      family: w.family || '',
      vehicle: w.vehicle || '',
      list_type: w.list_type || 'whitelist',
      note: w.note || '',
    })
  }

  const save = async () => {
    setErr('')
    if (!form.plate.trim()) { setErr('شماره پلاک الزامی است'); return }
    if (!form.first_name.trim() && !form.family.trim()) {
      setErr('نام یا نام خانوادگی را وارد کنید')
      return
    }
    setBusy(true)
    try {
      const body = {
        plate: form.plate,
        first_name: form.first_name,
        family: form.family,
        vehicle: form.vehicle,
        list_type: form.list_type,
        note: form.note,
      }
      const r = form.id ? await api.updateWatch(form.id, body) : await api.addWatch(body)
      setMsg(
        `«${form.first_name} ${form.family}» ${form.id ? 'ویرایش شد' : 'ثبت شد'}` +
        (r.parsed?.province ? ` — ${r.parsed.province}${r.parsed.area ? ' / ' + r.parsed.area : ''}` : ''),
      )
      setForm(null)
      load()
    } catch (e) {
      setErr(e.message)
    } finally {
      setBusy(false)
    }
  }

  const del = async (id) => {
    if (!confirm('این فرد از لیست حذف شود؟')) return
    await api.deleteWatch(id)
    load()
  }

  const black = items.filter((i) => i.list_type === 'blacklist')
  const white = items.filter((i) => i.list_type === 'whitelist')

  const Table = ({ rows }) =>
    rows.length === 0 ? (
      <div className="empty">خالی است</div>
    ) : (
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>پلاک</th><th>نام</th><th>نام خانوادگی</th><th>خودرو</th><th>توضیح</th><th></th>
            </tr>
          </thead>
          <tbody>
            {rows.map((w) => (
              <tr key={w.id}>
                <td><span className="plate-chip">{toFa(w.plate)}</span></td>
                <td>{w.first_name || <span className="muted">—</span>}</td>
                <td>{w.family || <span className="muted">—</span>}</td>
                <td className="muted">{w.vehicle || '—'}</td>
                <td className="muted">{w.note || '—'}</td>
                <td>
                  <div className="row" style={{ gap: 4 }}>
                    <button className="btn sm" onClick={() => edit(w)}>ویرایش</button>
                    <button className="btn sm danger" onClick={() => del(w.id)}>حذف</button>
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    )

  return (
    <>
      <div className="spread" style={{ marginBottom: 14 }}>
        <div className="row">
          <span className="pill">{toFa(white.length)} مجاز</span>
          <span className="pill">{toFa(black.length)} غیرمجاز</span>
        </div>
        <button className="btn primary" onClick={open}>+ افزودن فرد</button>
      </div>

      {msg && <div className="pill" style={{ marginBottom: 12, color: 'var(--green)' }}>{msg}</div>}

      <div className="grid cards-2">
        <div className="card">
          <div className="spread" style={{ marginBottom: 10 }}>
            <div className="section-title">لیست سفید (مجاز)</div>
            <span className="tag green">{toFa(white.length)} نفر</span>
          </div>
          <Table rows={white} />
        </div>
        <div className="card">
          <div className="spread" style={{ marginBottom: 10 }}>
            <div className="section-title">لیست سیاه (غیرمجاز)</div>
            <span className="tag red">{toFa(black.length)} نفر</span>
          </div>
          <Table rows={black} />
        </div>
      </div>

      {form && (
        <div className="modal-bg" onClick={close}>
          <div className="card modal" onClick={(e) => e.stopPropagation()}>
            <div className="spread" style={{ marginBottom: 14 }}>
              <div className="section-title">
                {form.id
                  ? `ویرایش «${form.first_name} ${form.family}»`
                  : 'افزودن فرد به لیست'}
              </div>
              <button className="btn sm" onClick={close}>بستن</button>
            </div>
            {err && <div className="err">{err}</div>}

            <div className="grid" style={{ gap: 12 }}>
              <div className="row">
                <div className="field" style={{ flex: 1 }}>
                  <label>نام</label>
                  <input className="input" value={form.first_name}
                         onChange={(e) => setForm({ ...form, first_name: e.target.value })}
                         placeholder="مثلاً علی" />
                </div>
                <div className="field" style={{ flex: 1 }}>
                  <label>نام خانوادگی</label>
                  <input className="input" value={form.family}
                         onChange={(e) => setForm({ ...form, family: e.target.value })}
                         placeholder="مثلاً رضایی" />
                </div>
              </div>

              <div className="field">
                <label>شماره پلاک</label>
                <PlateInput value={form.plate} letters={letters}
                                  onChange={(v) => setForm({ ...form, plate: v })} />
              </div>

              <div className="row">
                <div className="field" style={{ flex: 1 }}>
                  <label>نوع خودرو</label>
                  <input className="input" list="vehicle-types" value={form.vehicle}
                         onChange={(e) => setForm({ ...form, vehicle: e.target.value })}
                         placeholder="سواری، وانت، کامیون…" />
                  <datalist id="vehicle-types">
                    {VEHICLES.map((v) => <option key={v} value={v} />)}
                  </datalist>
                </div>
                <div className="field" style={{ flex: 1 }}>
                  <label>وضعیت</label>
                  <select className="input" value={form.list_type}
                          onChange={(e) => setForm({ ...form, list_type: e.target.value })}>
                    <option value="whitelist">مجاز (لیست سفید)</option>
                    <option value="blacklist">غیرمجاز (لیست سیاه)</option>
                  </select>
                </div>
              </div>

              <div className="field">
                <label>توضیح (اختیاری)</label>
                <input className="input" value={form.note}
                       onChange={(e) => setForm({ ...form, note: e.target.value })}
                       placeholder="مثلاً پرسنل شیفت شب" />
              </div>
            </div>

            <div className="right" style={{ marginTop: 16 }}>
              <button className="btn" onClick={close}>انصراف</button>
              <button className="btn primary" disabled={busy} onClick={save}>
                {busy ? 'در حال ذخیره…' : 'ذخیره'}
              </button>
            </div>
          </div>
        </div>
      )}
    </>
  )
}
