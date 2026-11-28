import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, toFa, fmtTime, fmtDate, plateParts } from '../api'

const SIZES = [12, 24, 48, 96]

export default function Gallery() {
  const [items, setItems] = useState([])
  const [limit, setLimit] = useState(24)
  const [cam, setCam] = useState('')
  const [cams, setCams] = useState([])
  const [zoom, setZoom] = useState(null)
  const [busy, setBusy] = useState(false)
  const nav = useNavigate()

  const load = () => {
    setBusy(true)
    api
      .frames(limit, cam || undefined)
      .then((r) => setItems(r.items))
      .catch(() => {})
      .finally(() => setBusy(false))
  }

  useEffect(() => {
    api.cameras().then(setCams).catch(() => {})
  }, [])
  useEffect(() => {
    load()
    const t = setInterval(load, 15000)
    return () => clearInterval(t)
  }, [limit, cam])

  return (
    <>
      <div className="spread" style={{ marginBottom: 14, flexWrap: 'wrap', gap: 10 }}>
        <div className="row" style={{ gap: 8 }}>
          <span className="pill">{toFa(items.length)} قاب</span>
          <select className="input" style={{ width: 190 }} value={cam} onChange={(e) => setCam(e.target.value)}>
            <option value="">همه دوربین‌ها</option>
            {cams.map((c) => (
              <option key={c.id} value={c.id}>{c.name}</option>
            ))}
          </select>
          <select className="input" style={{ width: 130 }} value={limit} onChange={(e) => setLimit(Number(e.target.value))}>
            {SIZES.map((n) => (
              <option key={n} value={n}>{toFa(n)} قاب</option>
            ))}
          </select>
        </div>
        <button className="btn sm" onClick={load} disabled={busy}>{busy ? 'در حال بارگذاری…' : 'به‌روزرسانی'}</button>
      </div>

      {items.length === 0 && (
        <div className="card"><div className="empty">
          هنوز قاب کاملی ذخیره نشده — در تنظیمات گزینه «ذخیره تصویر کامل هر تردد» باید فعال باشد.
        </div></div>
      )}

      <div className="shot-grid">
        {items.map((it) => {
          const { p1, letter, p2, region } = plateParts(it)
          return (
            <div className="shot" key={it.id} onClick={() => nav(`/detection/${it.id}`)}>
              <img src={it.frame_url} alt="" loading="lazy" />
              <div className="shot-overlay">
                <div className="shot-plate">
                  <span>{p1}</span>
                  {letter && <span className="shot-letter">{letter}</span>}
                  <span>{p2 || (it.plate || '').slice(0, -2)}</span>
                  {region && <span className="shot-region">{region}</span>}
                </div>
                <div className="shot-meta">
                  <span>{fmtTime(it.ts)}</span>
                  <span>{it.camera_name || '—'}</span>
                </div>
              </div>
              {it.list_match === 'blacklist' && <span className="shot-badge red">لیست سیاه</span>}
              {it.plate_type === 'freezone' && <span className="shot-badge teal">منطقه آزاد</span>}
              <button
                className="shot-zoom"
                title="بزرگ‌نمایی"
                onClick={(e) => { e.stopPropagation(); setZoom(it) }}
              >⛶</button>
            </div>
          )
        })}
      </div>

      {zoom && (
        <div className="modal-bg" onClick={() => setZoom(null)}>
          <div className="card modal" style={{ width: 'min(1200px, 100%)' }} onClick={(e) => e.stopPropagation()}>
            <div className="spread" style={{ marginBottom: 10 }}>
              <div className="section-title">
                {plateParts(zoom).p1}{plateParts(zoom).letter}{plateParts(zoom).p2} · {fmtDate(zoom.ts)} {fmtTime(zoom.ts)}
              </div>
              <div className="row" style={{ gap: 8 }}>
                <button className="btn sm" onClick={() => nav(`/detection/${zoom.id}`)}>جزئیات</button>
                <button className="btn sm" onClick={() => setZoom(null)}>بستن</button>
              </div>
            </div>
            <img src={zoom.frame_url} alt="" style={{ width: '100%', borderRadius: 10 }} />
          </div>
        </div>
      )}
    </>
  )
}
