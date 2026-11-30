import { useEffect, useMemo, useState } from 'react'
import { api, toFa, fmtTime, fmtDate } from '../api'
import { PlateChip } from './Dashboard.jsx'
import PlateInput from '../components/PlateInput.jsx'
import JalaliDatePicker from '../components/JalaliDatePicker.jsx'
import ClockTimePicker from '../components/ClockTimePicker.jsx'
import ProvinceCityFilter from '../components/ProvinceCityFilter.jsx'

const EMPTY = {
  plate: '', camera_id: '', province: '', area: '', list_match: '',
  date_from: '', date_to: '', time_from: '', time_to: '',
}

const todayISO = () => {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

export default function Detections() {
  const [items, setItems] = useState([])
  const [cams, setCams] = useState([])
  const [letters, setLetters] = useState([])
  const [f, setF] = useState(EMPTY)
  const [busy, setBusy] = useState(false)
  const [limit, setLimit] = useState(100)

  // the pickers keep a date and a time apart; the API takes one timestamp
  const filterQs = useMemo(() => {
    const p = new URLSearchParams()
    Object.entries(f).forEach(([k, v]) => {
      if (!v) return
      if (k === 'time_from' || k === 'time_to') return
      p.set(k, v)
    })
    if (f.date_from) p.set('date_from', f.time_from ? `${f.date_from}T${f.time_from}` : f.date_from)
    if (f.date_to) p.set('date_to', f.time_to ? `${f.date_to}T${f.time_to}` : f.date_to)
    if (f.time_from && !f.date_from) p.set('date_from', `${todayISO()}T${f.time_from}`)
    return p.toString()
  }, [f])
  const qs = useMemo(() => `?${filterQs}&limit=${limit}`, [filterQs, limit])

  const load = () => {
    setBusy(true)
    api.detections(qs).then((r) => setItems(r.items)).catch(() => {}).finally(() => setBusy(false))
  }

  useEffect(() => {
    api.cameras().then(setCams).catch(() => {})
    api.plateData().then((d) => setLetters(d.letters_detail || (d.letters || []).map((l) => ({ letter: l, label: '' })))).catch(() => {})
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
      <div className="card filters" style={{ marginBottom: 12 }}>
        <div className="field">
          <label>شماره پلاک</label>
          <PlateInput size="md" value={f.plate} letters={letters} onChange={(v) => setF({ ...f, plate: v })} />
        </div>
        <div className="field">
          <label>دوربین</label>
          <select className="input" value={f.camera_id} onChange={set('camera_id')}>
            <option value="">همه</option>
            {cams.map((c) => (
              <option key={c.id} value={c.id}>{c.name}</option>
            ))}
          </select>
        </div>
        <ProvinceCityFilter
          province={f.province}
          city={f.area}
          onChange={({ province, city }) => setF({ ...f, province, area: city })}
        />
        <div className="field">
          <label>لیست</label>
          <select className="input" value={f.list_match} onChange={set('list_match')}>
            <option value="">همه</option>
            <option value="blacklist">سیاه</option>
            <option value="whitelist">سفید</option>
          </select>
        </div>
        <JalaliDatePicker label="از تاریخ" value={f.date_from}
                          onChange={(v) => setF({ ...f, date_from: v })} />
        <ClockTimePicker label="از ساعت" value={f.time_from}
                         onChange={(v) => setF({ ...f, time_from: v })} />
        <JalaliDatePicker label="تا تاریخ" value={f.date_to}
                          onChange={(v) => setF({ ...f, date_to: v })} />
        <ClockTimePicker label="تا ساعت" value={f.time_to}
                         onChange={(v) => setF({ ...f, time_to: v })} />
        <div className="filters-actions">
          <button className="btn sm" onClick={() => setF(EMPTY)}>پاک کردن</button>
          <a className="btn sm" href={api.exportUrl('?' + filterQs)}>خروجی CSV</a>
          <a className="btn sm primary" href={api.pdfUrl('?' + filterQs)}>خروجی PDF</a>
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
              <th>شخص</th>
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
                <td>
                  {d.person ? (
                    <span title={d.person.vehicle || d.person.note || ''}>
                      <span className={'tag ' + (d.person.list_type === 'blacklist' ? 'red' : 'green')}>
                        {[d.person.first_name, d.person.family].filter(Boolean).join(' ') || d.person.name}
                      </span>
                      {d.person.vehicle && <span className="muted" style={{ fontSize: 11.5, marginInlineStart: 4 }}>{d.person.vehicle}</span>}
                    </span>
                  ) : (
                    <span className="muted">—</span>
                  )}
                </td>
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
