import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api, plateParts, toFa, fmtTime, fmtDate } from '../api'
import { PlateChip } from './Dashboard.jsx'

const DIR = { entry: 'ورود', exit: 'خروج', both: 'دو طرفه' }

function Row({ label, value, mono }) {
  return (
    <div className="kv">
      <div className="kv-k">{label}</div>
      <div className={'kv-v' + (mono ? ' mono' : '')}>{value ?? '—'}</div>
    </div>
  )
}

function BigPlate({ d }) {
  const { p1, letter, p2, region, freezone } = plateParts(d)
  return (
    <div className="plate-hero">
      <span className="pp-num">{p1}</span>
      {!freezone && <span className="pp-letter">{letter}</span>}
      {p2 && <span className="pp-num">{p2}</span>}
      {region && <span className="pp-region">{region}</span>}
    </div>
  )
}

export default function DetectionDetail() {
  const { id } = useParams()
  const nav = useNavigate()
  const [d, setD] = useState(null)
  const [err, setErr] = useState('')
  const [zoom, setZoom] = useState(null)

  useEffect(() => {
    let alive = true
    setD(null)
    setErr('')
    api
      .detail(id)
      .then((r) => alive && setD(r))
      .catch((e) => alive && setErr(e.message))
    return () => {
      alive = false
    }
  }, [id])

  if (err) return <div className="err">این رکورد یافت نشد: {err}</div>
  if (!d) return <div className="card"><div className="empty">در حال بارگذاری…</div></div>

  const p = d.parsed || {}
  const sum = d.summary || {}
  const bbox = Array.isArray(d.bbox) ? d.bbox : null

  return (
    <>
      <div className="spread" style={{ marginBottom: 14 }}>
        <button className="btn sm" onClick={() => nav(-1)}>→ بازگشت</button>
        <div className="row" style={{ gap: 8 }}>
          {d.list_match === 'blacklist' && <span className="tag red">لیست سیاه</span>}
          {d.list_match === 'whitelist' && <span className="tag green">لیست سفید</span>}
          <Link className="btn sm" to="/detections">تاریخچه تردد</Link>
        </div>
      </div>

      <div className="detail-hero card">
        <div>
          <div className="stat-label">شماره پلاک</div>
          <BigPlate d={d} />
          <div className="row" style={{ gap: 8, marginTop: 10 }}>
            <span className="tag tl">{d.province || p.province || 'نامشخص'}</span>
            {(d.area || p.area) && <span className="tag">{d.area || p.area}</span>}
            <span className="tag">{d.usage || p.usage || 'نامشخص'}</span>
            <span className="tag">کد {toFa(d.region || p.region || '—')}</span>
            {p.plate_type === 'freezone' && <span className="tag amber">پلاک منطقه آزاد</span>}
            {d.vehicle && <span className="tag tl">{d.vehicle}</span>}
            {Number(d.votes) > 1 && <span className="tag green">{toFa(d.votes)} رأی</span>}
            {d.person && (
              <span className={'tag ' + (d.person.list_type === 'blacklist' ? 'red' : 'green')}>
                {[d.person.first_name, d.person.family].filter(Boolean).join(' ') || d.person.name}
                {d.person.vehicle ? ` — ${d.person.vehicle}` : ''}
              </span>
            )}
          </div>
        </div>
        <div
          className="detail-hero-img"
          onClick={() => d.crop_url && setZoom({ src: d.crop_url, title: 'برش پلاک' })}
          title="بزرگ‌نمایی برش پلاک"
        >
          {d.crop_url ? <img src={d.crop_url} alt="plate" /> : <div className="empty">تصویر برش موجود نیست</div>}
        </div>
      </div>

      <div className="grid detail-grid">
        <div className="card">
          <div className="spread" style={{ marginBottom: 10 }}>
            <div className="section-title">تصویر کامل لحظه تشخیص</div>
            {d.frame_url && (
              <button className="btn sm" onClick={() => setZoom({ src: d.frame_url, title: 'قاب کامل' })}>
                بزرگ‌نمایی
              </button>
            )}
          </div>
          {d.frame_url ? (
            <div className="frame-wrap" onClick={() => setZoom({ src: d.frame_url, title: 'قاب کامل' })}>
              <img src={d.frame_url} alt="frame" />
            </div>
          ) : (
            <div className="empty">
              قاب کامل برای این رکورد ذخیره نشده است
              <div className="hint" style={{ marginTop: 8 }}>
                ترددهای جدید همراه با تصویر کامل ذخیره می‌شوند.
              </div>
            </div>
          )}
        </div>

        <div className="card">
          <div className="section-title" style={{ marginBottom: 12 }}>جزئیات تکمیلی</div>
          <Row label="تاریخ" value={fmtDate(d.ts)} />
          <Row label="ساعت" value={fmtTime(d.ts)} mono />
          <Row label="دوربین" value={d.camera_name || 'بارگذاری تصویر'} />
          <Row label="جهت تردد" value={DIR[d.direction] || '—'} />
          <Row label="اعتماد تشخیص قالب" value={toFa(Math.round((d.det_conf || 0) * 100)) + '٪'} mono />
          <Row label="اعتماد خواندن حروف" value={toFa(Math.round((d.ocr_conf || 0) * 100)) + '٪'} mono />
          <Row label="زمان پردازش" value={d.latency_ms ? toFa(Math.round(d.latency_ms)) + ' ms' : '—'} mono />
          <Row
            label="بخش‌های پلاک"
            value={`${toFa(d.part1 || p.part1)} · ${d.letter || p.letter} · ${toFa(d.part2 || p.part2)} · ${toFa(d.region || p.region)}`}
          />
          <Row label="مختصات کادر" value={bbox ? bbox.map((v) => toFa(v)).join(' , ') : '—'} mono />
          <Row label="شناسه رکورد" value={toFa(d.id)} mono />
          <Row label="تعداد مشاهده این پلاک" value={toFa(sum.sightings ?? 0)} />
          <Row label="اولین مشاهده" value={sum.first_seen ? `${fmtDate(sum.first_seen)} ${fmtTime(sum.first_seen)}` : '—'} />
          <Row label="آخرین مشاهده" value={sum.last_seen ? `${fmtDate(sum.last_seen)} ${fmtTime(sum.last_seen)}` : '—'} />
        </div>
      </div>

      <div className="section-head">
        <div className="section-title">تاریخچه این پلاک</div>
        <span className="tag">{toFa((d.history || []).length)} مشاهده</span>
      </div>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>تصویر</th>
              <th>پلاک</th>
              <th>دوربین</th>
              <th>جهت</th>
              <th>تاریخ</th>
              <th>ساعت</th>
              <th>اعتماد</th>
              <th>لیست</th>
            </tr>
          </thead>
          <tbody>
            {(d.history || []).map((h) => (
              <tr
                key={h.id}
                onClick={() => h.id !== d.id && nav(`/detection/${h.id}`)}
                style={{ cursor: h.id !== d.id ? 'pointer' : 'default', background: h.id === d.id ? '#16232f' : undefined }}
              >
                <td>
                  {h.crop_url ? <img className="thumb" src={h.crop_url} alt="" loading="lazy" /> : <span className="muted">—</span>}
                </td>
                <td><PlateChip d={{ ...d, id: h.id }} link={false} /></td>
                <td className="muted">{h.camera_name || '—'}</td>
                <td className="muted">{DIR[h.direction] || '—'}</td>
                <td className="mono muted">{fmtDate(h.ts)}</td>
                <td className="mono muted">{fmtTime(h.ts)}</td>
                <td className="mono muted">{toFa(Math.round((h.ocr_conf || 0) * 100))}٪</td>
                <td>
                  {h.list_match === 'blacklist' ? (
                    <span className="tag red">سیاه</span>
                  ) : h.list_match === 'whitelist' ? (
                    <span className="tag green">سفید</span>
                  ) : (
                    <span className="muted">—</span>
                  )}
                </td>
              </tr>
            ))}
            {(d.history || []).length === 0 && (
              <tr><td colSpan={8}><div className="empty">مشاهده دیگری ثبت نشده</div></td></tr>
            )}
          </tbody>
        </table>
      </div>

      {(d.cameras_seen || []).length > 0 && (
        <>
          <div className="section-head">
            <div className="section-title">دوربین‌هایی که این پلاک را دیده‌اند</div>
          </div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr><th>دوربین</th><th>جهت</th><th>تعداد</th><th>آخرین مشاهده</th></tr>
              </thead>
              <tbody>
                {d.cameras_seen.map((c, i) => (
                  <tr key={i}>
                    <td>{c.camera_name || '—'}</td>
                    <td className="muted">{DIR[c.direction] || '—'}</td>
                    <td className="mono">{toFa(c.hits)}</td>
                    <td className="mono muted">{fmtDate(c.last_seen)} {fmtTime(c.last_seen)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}

      {zoom && (
        <div className="modal-bg" onClick={() => setZoom(null)}>
          <div className="card modal" style={{ width: 'min(1100px, 100%)' }} onClick={(e) => e.stopPropagation()}>
            <div className="spread" style={{ marginBottom: 10 }}>
              <div className="section-title">{zoom.title}</div>
              <button className="btn sm" onClick={() => setZoom(null)}>بستن</button>
            </div>
            <img src={zoom.src} alt="" style={{ width: '100%', borderRadius: 10 }} />
          </div>
        </div>
      )}
    </>
  )
}
