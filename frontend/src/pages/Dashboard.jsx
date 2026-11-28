import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, wsUrl, toFa, fmtTime, plateParts } from '../api'

export function PlateChip({ d, small, link = true, big = false }) {
  const { p1, letter, p2, region } = plateParts(d)
  const chip = (
    <span
      className={'plate-chip' + (small ? ' dark' : '') + (big ? ' big' : '')}
      title="مشاهده جزئیات پلاک"
    >
      <span className="pp-num">{p1}</span>
      <span className="pp-letter">{letter}</span>
      <span className="pp-num">{p2}</span>
      {region && <span className="pp-region">{region}</span>}
    </span>
  )
  if (!link || !d.id) return chip
  return (
    <Link to={`/detection/${d.id}`} className="plate-link" onClick={(e) => e.stopPropagation()}>
      {chip}
    </Link>
  )
}

export default function Dashboard() {
  const [stats, setStats] = useState(null)
  const [recent, setRecent] = useState([])
  const [feed, setFeed] = useState([])
  const feedRef = useRef(null)

  const load = () => {
    api.stats().then(setStats).catch(() => {})
    api.detections('?limit=8').then((r) => setRecent(r.items)).catch(() => {})
  }

  useEffect(() => {
    load()
    const t = setInterval(load, 10000)
    return () => clearInterval(t)
  }, [])

  useEffect(() => {
    let ws
    let retry
    const connect = () => {
      ws = new WebSocket(wsUrl())
      ws.onmessage = (ev) => {
        try {
          const msg = JSON.parse(ev.data)
          if (msg.type === 'detection') {
            setFeed((f) => [msg.data, ...f].slice(0, 25))
            load()
          }
        } catch { /* ignore */ }
      }
      ws.onclose = () => (retry = setTimeout(connect, 3000))
    }
    connect()
    return () => {
      clearTimeout(retry)
      ws?.close()
    }
  }, [])

  const max = Math.max(1, ...(stats?.hourly || []).map((h) => h.c))
  const hours = Array.from({ length: 24 }, (_, i) => {
    const key = String(i).padStart(2, '0')
    return { h: key, c: stats?.hourly?.find((x) => x.h === key)?.c || 0 }
  })
  const provMax = Math.max(1, ...(stats?.top_provinces || []).map((p) => p.c))

  return (
    <>
      <div className="grid cards-4">
        <div className="card">
          <div className="stat-label">تردد امروز</div>
          <div className="stat-value">{toFa(stats?.today ?? 0)}</div>
          <div className="stat-foot">پلاک‌های خوانده‌شده از ابتدای امروز</div>
        </div>
        <div className="card">
          <div className="stat-label">پلاک یکتا</div>
          <div className="stat-value">{toFa(stats?.unique_plates ?? 0)}</div>
          <div className="stat-foot">مجموع کل تاریخچه</div>
        </div>
        <div className="card">
          <div className="stat-label">هشدار لیست سیاه</div>
          <div className="stat-value" style={{ color: stats?.blacklist_hits ? 'var(--red)' : undefined }}>
            {toFa(stats?.blacklist_hits ?? 0)}
          </div>
          <div className="stat-foot">پلاک‌های ممنوع مشاهده‌شده</div>
        </div>
        <div className="card">
          <div className="stat-label">دوربین‌های ثبت‌شده</div>
          <div className="stat-value">{toFa(stats?.cameras ?? 0)}</div>
          <div className="stat-foot">
            <Link to="/cameras" style={{ color: 'var(--teal)' }}>مدیریت دوربین‌ها ←</Link>
          </div>
        </div>
      </div>

      <div className="grid cards-2" style={{ marginTop: 14 }}>
        <div className="card">
          <div className="spread">
            <div className="section-title">تردد ساعتی امروز</div>
            <span className="tag">{toFa(stats?.today ?? 0)} تردد</span>
          </div>
          <div className="bars">
            {hours.map((h) => (
              <div
                key={h.h}
                className={'bar' + (h.c ? '' : ' zero')}
                style={{ height: h.c ? `${Math.max(4, (h.c / max) * 100)}%` : '4px' }}
                title={`ساعت ${toFa(h.h)} — ${toFa(h.c)} تردد`}
              />
            ))}
          </div>
          <div className="bar-labels">
            {hours.map((h, i) => (
              <span key={h.h}>{i % 3 === 0 ? toFa(h.h) : ''}</span>
            ))}
          </div>
        </div>

        <div className="card">
          <div className="section-title">بیشترین استان‌ها</div>
          <div style={{ marginTop: 14 }}>
            {(stats?.top_provinces || []).length === 0 && <div className="empty">داده‌ای ثبت نشده</div>}
            {(stats?.top_provinces || []).map((p) => (
              <div className="pv-row" key={p.province}>
                <div className="pv-name">{p.province}</div>
                <div className="pv-bar">
                  <div className="pv-fill" style={{ width: `${(p.c / provMax) * 100}%` }} />
                </div>
                <div className="mono" style={{ width: 42, textAlign: 'left', color: 'var(--muted)', fontSize: 12, whiteSpace: 'nowrap' }}>
                  {toFa(p.c)}
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>

      <div className="section-head">
        <div className="section-title">آخرین ترددها</div>
        <Link to="/detections" className="btn sm">مشاهده همه</Link>
      </div>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>تصویر</th>
              <th>پلاک</th>
              <th>استان</th>
              <th>کاربری</th>
              <th>دوربین</th>
              <th>ساعت</th>
              <th>اعتماد</th>
            </tr>
          </thead>
          <tbody>
            {recent.map((d) => (
              <tr key={d.id} onClick={() => (window.location.href = `/detection/${d.id}`)} style={{ cursor: 'pointer' }}>
                <td>
                  {d.snapshot ? (
                    <img className="thumb" src={api.snapshotUrl(d.snapshot)} alt="" />
                  ) : (
                    <span className="muted">—</span>
                  )}
                </td>
                <td><PlateChip d={d} /></td>
                <td><span className="tag tl">{d.province || '—'}</span></td>
                <td><span className="tag">{d.usage || '—'}</span></td>
                <td className="muted">{d.camera_name || 'بارگذاری'}</td>
                <td className="mono muted">{fmtTime(d.ts)}</td>
                <td className="mono muted">{toFa(Math.round((d.ocr_conf || 0) * 100))}%</td>
              </tr>
            ))}
            {recent.length === 0 && (
              <tr>
                <td colSpan={7}>
                  <div className="empty">هنوز ترددی ثبت نشده — یک دوربین اضافه کنید یا تصویر آزمایشی بفرستید</div>
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      <div className="section-head">
        <div className="section-title">جریان زنده رویدادها</div>
        <span className="pill">
          <span className={'dot ' + (feed.length ? 'on' : '')} />
          {feed.length ? 'دریافت رویداد' : 'در انتظار رویداد'}
        </span>
      </div>
      <div className="card" ref={feedRef}>
        <div className="feed">
          {feed.length === 0 && <div className="empty">با عبور خودرو از دوربین، پلاک‌ها همین‌جا ظاهر می‌شوند</div>}
          {feed.map((d, i) => (
            <div
              className="feed-item"
              key={d.id ?? i}
              onClick={() => d.id && (window.location.href = `/detection/${d.id}`)}
              style={{ cursor: d.id ? 'pointer' : 'default' }}
            >
              {d.snapshot && <img className="feed-img" src={api.snapshotUrl(d.snapshot)} alt="" />}
              <div style={{ flex: 1 }}>
                <PlateChip d={d} />
                <div className="feed-meta">
                  {d.camera_name} · {d.direction === 'entry' ? 'ورود' : d.direction === 'exit' ? 'خروج' : '—'} ·{' '}
                  {d.province} · {fmtTime(d.ts)}
                </div>
              </div>
              {d.list_match === 'blacklist' && <span className="tag red">لیست سیاه</span>}
              {d.list_match === 'whitelist' && <span className="tag green">لیست سفید</span>}
            </div>
          ))}
        </div>
      </div>
    </>
  )
}
