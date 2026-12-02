import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { api, wsUrl, toFa, fmtTime } from '../api'
import { PlateChip } from './Dashboard.jsx'

const STATUS_FA = {
  online: 'آنلاین',
  connecting: 'اتصال…',
  reconnecting: 'اتصال مجدد…',
  offline: 'قطع',
  error: 'خطا',
  stopped: 'متوقف',
  idle: 'آماده',
}

export default function Live({ canManage = false }) {
  const [cams, setCams] = useState([])
  const [zoom, setZoom] = useState(null)
  const [events, setEvents] = useState([])
  const streams = useRef({})

  const load = () => api.cameras().then(setCams).catch(() => {})
  useEffect(() => {
    load()
    const t = setInterval(load, 6000)
    return () => clearInterval(t)
  }, [])

  useEffect(() => {
    let ws
    let retry
    const connect = () => {
      ws = new WebSocket(wsUrl())
      ws.onmessage = (ev) => {
        try {
          const m = JSON.parse(ev.data)
          if (m.type === 'detection') setEvents((e) => [m.data, ...e].slice(0, 30))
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

  return (
    <>
      <div className="spread" style={{ marginBottom: 12 }}>
        <div className="row">
          <span className="pill">
            <span className="dot on" /> {toFa(cams.filter((c) => c.state?.status === 'online').length)} آنلاین
          </span>
          <span className="pill">{toFa(cams.length)} دوربین ثبت‌شده</span>
        </div>
        <Link className="btn sm" to="/cameras">مدیریت دوربین‌ها</Link>
      </div>

      {cams.length === 0 && (
        <div className="card">
          <div className="empty">
            هیچ دوربینی ثبت نشده است.
            <br />
            <br />
            <Link className="btn primary" to="/cameras">افزودن دوربین</Link>
          </div>
        </div>
      )}

      <div className="cam-grid">
        {cams.map((c) => {
          const st = c.state || {}
          const online = st.status === 'online'
          return (
            <div className="cam-card" key={c.id}>
              <div className="cam-head">
                <div>
                  <div className="cam-name">{c.name}</div>
                  <div className="muted" style={{ fontSize: 11, marginTop: 2 }}>
                    {c.direction === 'entry' ? 'ورودی' : c.direction === 'exit' ? 'خروجی' : 'دو طرفه'} ·{' '}
                    {c.url.length > 34 ? c.url.slice(0, 34) + '…' : c.url}
                  </div>
                </div>
                <span className="pill">
                  <span className={'dot ' + (online ? 'on' : st.status === 'error' || st.status === 'offline' ? 'off' : 'warn')} />
                  {STATUS_FA[st.status] || st.status}
                </span>
              </div>
              <div className="cam-body" onClick={() => setZoom(c)} style={{ cursor: 'zoom-in' }}>
                <img src={api.previewUrl(c.id)} alt={c.name} />
              </div>
              <div className="cam-foot">
                <span>فریم: {toFa(st.frames_read ?? 0)}</span>
                <span>پلاک: {toFa(st.plates_read ?? 0)}</span>
                <span>FPS: {toFa(c.fps_limit)}</span>
                <span style={{ marginInlineStart: 'auto' }}>
                  {canManage && (c.enabled ? (
                    <button className="btn sm" onClick={() => api.stopCamera(c.id).then(load)}>توقف</button>
                  ) : (
                    <button className="btn sm primary" onClick={() => api.startCamera(c.id).then(load)}>شروع</button>
                  ))}
                </span>
              </div>
            </div>
          )
        })}
      </div>

      <div className="section-head">
        <div className="section-title">رویدادهای همین لحظه</div>
        <span className="muted" style={{ fontSize: 12 }}>{toFa(events.length)} رویداد</span>
      </div>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>زمان</th>
              <th>دوربین</th>
              <th>پلاک</th>
              <th>استان</th>
              <th>جهت</th>
              <th>هشدار</th>
            </tr>
          </thead>
          <tbody>
            {events.map((e, i) => (
              <tr key={e.id ?? i}>
                <td className="mono muted">{fmtTime(e.ts)}</td>
                <td>{e.camera_name}</td>
                <td><PlateChip d={e} /></td>
                <td><span className="tag tl">{e.province}</span></td>
                <td className="muted">{e.direction === 'entry' ? 'ورود' : e.direction === 'exit' ? 'خروج' : '—'}</td>
                <td>
                  {e.list_match === 'blacklist' && <span className="tag red">لیست سیاه</span>}
                  {e.list_match === 'whitelist' && <span className="tag green">لیست سفید</span>}
                  {!e.list_match && <span className="muted">—</span>}
                  {e.person && (
                    <span className={'tag ' + (e.list_match === 'blacklist' ? 'red' : 'green')}
                          style={{ marginInlineStart: 6 }}>
                      {[e.person.first_name, e.person.family].filter(Boolean).join(' ') || e.person.name}
                      {e.person.vehicle ? ` · ${e.person.vehicle}` : ''}
                    </span>
                  )}
                </td>
              </tr>
            ))}
            {events.length === 0 && (
              <tr>
                <td colSpan={6}><div className="empty">در انتظار عبور خودرو…</div></td>
              </tr>
            )}
          </tbody>
        </table>
      </div>

      {zoom && (
        <div className="modal-bg" onClick={() => setZoom(null)}>
          <div className="card modal" style={{ width: 'min(1000px, 100%)' }} onClick={(e) => e.stopPropagation()}>
            <div className="spread" style={{ marginBottom: 10 }}>
              <div className="section-title">{zoom.name}</div>
              <button className="btn sm" onClick={() => setZoom(null)}>بستن</button>
            </div>
            <div className="cam-body" style={{ aspectRatio: '16/9', borderRadius: 10 }}>
              <img src={api.previewUrl(zoom.id)} alt="" />
            </div>
          </div>
        </div>
      )}
    </>
  )
}
