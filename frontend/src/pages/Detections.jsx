import { useEffect, useMemo, useState } from 'react'
import { api, toFa, fmtTime, fmtDate, PROVINCES } from '../api'
import { PlateChip } from './Dashboard.jsx'

export default function Detections() {
  const [items, setItems] = useState([])
  const [cams, setCams] = useState([])
  const [f, setF] = useState({ plate: '', camera_id: '', province: '', list_match: '', date_from: '', date_to: '' })
  const [busy, setBusy] = useState(false)
  const [limit, setLimit] = useState(100)

  const filterQs = useMemo(() => {
    const p = new URLSearchParams()
    Object.entries(f).forEach(([k, v]) => v && p.set(k, v))
    return p.toString()
  }, [f])
  const qs = useMemo(() => `?${filterQs}&limit=${limit}`, [filterQs, limit])

  const load = () => {
    setBusy(true)
    api.detections(qs).then((r) => setItems(r.items)).catch(() => {}).finally(() => setBusy(false))
  }

  useEffect(() => {
    api.cameras().then(setCams).catch(() => {})
  }, [])
  useEffect(() => {
    const t = setTimeout(load, 250)
    return () => clearTimeout(t)
  }, [qs])

  const set = (k) => (e) => {
    setF({ ...f, [k]: e.target.value })
    setLimit(100)
  }

  return (
    <>
      <div className="card" style={{ marginBottom: 14 }}>
        <div className="row">
          <div className="field" style={{ minWidth: 170 }}>
            <label>شماره پلاک</label>
            <input className="input" placeholder="مثلاً 55د632 یا 632" value={f.plate} onChange={set('plate')} />
          </div>
          <div className="field" style={{ minWidth: 160 }}>
            <label>دوربین</label>
            <select className="input" value={f.camera_id} onChange={set('camera_id')}>
              <option value="">همه دوربین‌ها</option>
              {cams.map((c) => (
                <option key={c.id} value={c.id}>{c.name}</option>
              ))}
            </select>
          </div>
          <div className="field" style={{ minWidth: 140 }}>
            <label>استان</label>
            <select className="input" value={f.province} onChange={set('province')}>
              <option value="">همه</option>
              {PROVINCES.map((p) => (
                <option key={p} value={p}>{p}</option>
              ))}
            </select>
          </div>
          <div className="field" style={{ minWidth: 130 }}>
            <label>وضعیت لیست</label>
            <select className="input" value={f.list_match} onChange={set('list_match')}>
              <option value="">همه</option>
              <option value="blacklist">لیست سیاه</option>
              <option value="whitelist">لیست سفید</option>
            </select>
          </div>
          <div className="field" style={{ minWidth: 145 }}>
            <label>از تاریخ</label>
            <input type="date" className="input" value={f.date_from} onChange={set('date_from')} />
          </div>
          <div className="field" style={{ minWidth: 145 }}>
            <label>تا تاریخ</label>
            <input type="date" className="input" value={f.date_to} onChange={set('date_to')} />
          </div>
          <div className="row" style={{ marginInlineStart: 'auto' }}>
            <button className="btn" onClick={() => setF({ plate: '', camera_id: '', province: '', list_match: '', date_from: '', date_to: '' })}>
              پاک کردن
            </button>
            <a className="btn primary" href={api.exportUrl('?' + filterQs)}>خروجی CSV</a>
          </div>
        </div>
      </div>

      <div className="spread" style={{ marginBottom: 10 }}>
        <div className="muted" style={{ fontSize: 12.5 }}>
          {busy ? 'در حال بارگذاری…' : `${toFa(items.length)} رکورد`}
        </div>
      </div>

      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>تصویر</th>
              <th>پلاک</th>
              <th>استان</th>
              <th>شهرستان</th>
              <th>کاربری</th>
              <th>دوربین</th>
              <th>جهت</th>
              <th>تاریخ</th>
              <th>ساعت</th>
              <th>اطمینان</th>
              <th>لیست</th>
            </tr>
          </thead>
          <tbody>
            {items.map((d) => (
              <tr key={d.id} onClick={() => (window.location.href = `/detection/${d.id}`)} style={{ cursor: 'pointer' }}>
                <td>
                  {d.snapshot ? (
                    <img className="thumb" src={api.snapshotUrl(d.snapshot)} alt="" loading="lazy" />
                  ) : (
                    <span className="muted">—</span>
                  )}
                </td>
                <td><PlateChip d={d} /></td>
                <td><span className="tag tl">{d.province || '—'}</span></td>
                <td className="muted">{d.area || '—'}</td>
                <td><span className="tag">{d.usage || '—'}</span></td>
                <td className="muted">{d.camera_name || '—'}</td>
                <td className="muted">{d.direction === 'entry' ? 'ورود' : d.direction === 'exit' ? 'خروج' : '—'}</td>
                <td className="mono muted">{fmtDate(d.ts)}</td>
                <td className="mono muted">{fmtTime(d.ts)}</td>
                <td className="mono muted">{toFa(Math.round((d.ocr_conf || 0) * 100))}%</td>
                <td>
                  {d.list_match === 'blacklist' ? (
                    <span className="tag red">سیاه</span>
                  ) : d.list_match === 'whitelist' ? (
                    <span className="tag green">سفید</span>
                  ) : (
                    <span className="muted">—</span>
                  )}
                </td>
              </tr>
            ))}
            {items.length === 0 && !busy && (
              <tr><td colSpan={10}><div className="empty">رکوردی با این فیلترها یافت نشد</div></td></tr>
            )}
          </tbody>
        </table>
      </div>
      {items.length >= limit && (
        <div className="right" style={{ marginTop: 12 }}>
          <button className="btn" onClick={() => setLimit(limit + 200)}>نمایش رکوردهای بیشتر</button>
        </div>
      )}
    </>
  )
}
