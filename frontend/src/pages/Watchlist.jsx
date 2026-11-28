import { useEffect, useState } from 'react'
import { api, toFa } from '../api'

export default function Watchlist() {
  const [items, setItems] = useState([])
  const [form, setForm] = useState({ plate: '', name: '', list_type: 'whitelist', note: '' })
  const [err, setErr] = useState('')
  const [msg, setMsg] = useState('')

  const load = () => api.watchlist().then(setItems).catch(() => {})
  useEffect(() => {
    load()
  }, [])

  const add = async () => {
    setErr('')
    setMsg('')
    if (!form.plate.trim()) {
      setErr('شماره پلاک را وارد کنید')
      return
    }
    try {
      const r = await api.addWatch(form)
      setMsg(
        r.parsed?.province
          ? `ثبت شد — استان ${r.parsed.province} · کاربری ${r.parsed.usage}`
          : 'پلاک ثبت شد',
      )
      setForm({ plate: '', name: '', list_type: form.list_type, note: '' })
      load()
    } catch (e) {
      setErr(e.message)
    }
  }

  const del = async (id) => {
    if (!confirm('این پلاک از لیست حذف شود؟')) return
    await api.deleteWatch(id)
    load()
  }

  const black = items.filter((i) => i.list_type === 'blacklist')
  const white = items.filter((i) => i.list_type === 'whitelist')

  const Table = ({ rows, tone }) =>
    rows.length === 0 ? (
      <div className="empty">خالی است</div>
    ) : (
      <div className="table-wrap">
        <table>
          <thead>
            <tr><th>پلاک</th><th>عنوان</th><th>توضیح</th><th></th></tr>
          </thead>
          <tbody>
            {rows.map((w) => (
              <tr key={w.id}>
                <td><span className="plate-chip">{toFa(w.plate)}</span></td>
                <td>{w.name || <span className="muted">—</span>}</td>
                <td className="muted">{w.note || '—'}</td>
                <td>
                  <button className="btn sm danger" onClick={() => del(w.id)}>حذف</button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    )

  return (
    <>
      <div className="card" style={{ marginBottom: 16 }}>
        <div className="section-title" style={{ marginBottom: 12 }}>افزودن پلاک به لیست</div>
        {err && <div className="err">{err}</div>}
        {msg && <div className="pill" style={{ marginBottom: 10, color: 'var(--green)' }}>{msg}</div>}
        <div className="row">
          <div className="field" style={{ minWidth: 190 }}>
            <label>شماره پلاک (بدون فاصله)</label>
            <input className="input" placeholder="55د63213" value={form.plate} onChange={(e) => setForm({ ...form, plate: e.target.value })} />
          </div>
          <div className="field" style={{ minWidth: 160 }}>
            <label>عنوان / مالک</label>
            <input className="input" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="مثلاً خودروی مدیریت" />
          </div>
          <div className="field" style={{ minWidth: 130 }}>
            <label>نوع لیست</label>
            <select className="input" value={form.list_type} onChange={(e) => setForm({ ...form, list_type: e.target.value })}>
              <option value="whitelist">لیست سفید</option>
              <option value="blacklist">لیست سیاه</option>
            </select>
          </div>
          <div className="field" style={{ minWidth: 180, flex: 1 }}>
            <label>توضیح</label>
            <input className="input" value={form.note} onChange={(e) => setForm({ ...form, note: e.target.value })} />
          </div>
          <button className="btn primary" onClick={add}>افزودن</button>
        </div>
        <div className="hint">
          فرمت پلاک: دو رقم + حرف + سه رقم + دو رقم کد استان.
          <div style={{ marginTop: 6 }}>
            نمونه: <code dir="ltr">55د63213</code> &nbsp;یا&nbsp; <code dir="ltr">55 د 632 13</code>
          </div>
        </div>
      </div>

      <div className="grid cards-2">
        <div className="card">
          <div className="spread" style={{ marginBottom: 10 }}>
            <div className="section-title">لیست سیاه (هشدار)</div>
            <span className="tag red">{toFa(black.length)} پلاک</span>
          </div>
          <Table rows={black} tone="red" />
        </div>
        <div className="card">
          <div className="spread" style={{ marginBottom: 10 }}>
            <div className="section-title">لیست سفید (مجاز)</div>
            <span className="tag green">{toFa(white.length)} پلاک</span>
          </div>
          <Table rows={white} tone="green" />
        </div>
      </div>
    </>
  )
}
