import { useEffect, useState } from 'react'
import { NavLink, Route, Routes, useLocation } from 'react-router-dom'
import { api, wsUrl, toFa } from './api'
import Dashboard from './pages/Dashboard.jsx'
import Live from './pages/Live.jsx'
import Detections from './pages/Detections.jsx'
import Cameras from './pages/Cameras.jsx'
import Watchlist from './pages/Watchlist.jsx'
import Sandbox from './pages/Sandbox.jsx'
import DetectionDetail from './pages/DetectionDetail.jsx'
import Settings from './pages/Settings.jsx'
import Gallery from './pages/Gallery.jsx'

const NAV = [
  { to: '/', label: 'داشبورد', icon: '▤' },
  { to: '/live', label: 'پایش زنده', icon: '◉' },
  { to: '/gallery', label: 'گالری قاب کامل', icon: '▦' },
  { to: '/detections', label: 'تاریخچه تردد', icon: '≡' },
  { to: '/cameras', label: 'دوربین‌ها', icon: '⛶' },
  { to: '/watchlist', label: 'لیست سفید / سیاه', icon: '⚑' },
  { to: '/sandbox', label: 'آزمایش تصویر', icon: '⇪' },
  { to: '/settings', label: 'تنظیمات', icon: '⚙' },
]

const TITLES = {
  '/': ['داشبورد', 'نمای کلی تردد و وضعیت سامانه'],
  '/live': ['پایش زنده', 'جریان تصویر دوربین‌ها همراه با کادر تشخیص'],
  '/detections': ['تاریخچه تردد', 'جست‌وجو، فیلتر و خروجی CSV'],
  '/cameras': ['مدیریت دوربین‌ها', 'افزودن RTSP، HTTP، وبکم یا فایل ویدئویی'],
  '/watchlist': ['لیست سفید و سیاه', 'پلاک‌های مجاز و ممنوع برای هشدار آنی'],
  '/sandbox': ['آزمایش تصویر', 'بارگذاری عکس و بررسی خروجی موتور تشخیص'],
  '/settings': ['تنظیمات', 'آستانه‌های تشخیص پلاک و حروف، و رفتار ثبت تردد'],
  '/gallery': ['گالری قاب کامل', 'همه تصاویر کامل لحظه تشخیص در یک نگاه'],
}

const titleFor = (path) =>
  TITLES[path] ||
  (path.startsWith('/detection/') ? ['جزئیات پلاک', 'تصویر کامل لحظه تشخیص و اطلاعات تکمیلی'] : TITLES['/'])

export default function App() {
  const loc = useLocation()
  const [health, setHealth] = useState(null)
  const [live, setLive] = useState(false)

  useEffect(() => {
    api.health().then(setHealth).catch(() => setHealth(null))
    const t = setInterval(() => api.health().then(setHealth).catch(() => {}), 15000)
    return () => clearInterval(t)
  }, [])

  useEffect(() => {
    let ws
    let retry
    const connect = () => {
      ws = new WebSocket(wsUrl())
      ws.onopen = () => setLive(true)
      ws.onclose = () => {
        setLive(false)
        retry = setTimeout(connect, 3000)
      }
      ws.onerror = () => ws.close()
    }
    connect()
    return () => {
      clearTimeout(retry)
      ws?.close()
    }
  }, [])

  const [title, sub] = titleFor(loc.pathname)

  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark">پ</div>
          <div>
            <div className="brand-title">پلاک‌خوان فارسی</div>
            <div className="brand-sub">Persian ANPR · v1.0</div>
          </div>
        </div>
        {NAV.map((n) => (
          <NavLink
            key={n.to}
            to={n.to}
            end={n.to === '/'}
            className={({ isActive }) => 'nav-item' + (isActive ? ' active' : '')}
          >
            <span className="nav-icon">{n.icon}</span>
            {n.label}
          </NavLink>
        ))}
        <div className="sidebar-foot">
          موتور: YOLO + CRNN · ONNX
          <br />
          {health ? `مدل‌ها بارگذاری شد` : 'در حال اتصال…'}
        </div>
      </aside>

      <main className="main">
        <div className="topbar">
          <div>
            <h1 className="page-title">{title}</h1>
            <div className="page-sub">{sub}</div>
          </div>
          <div className="row" style={{ gap: 8 }}>
            <span className="pill">
              <span className={'dot ' + (live ? 'on' : 'off')} />
              {live ? 'رویدادهای زنده' : 'بی‌اتصال'}
            </span>
            <span className="pill">
              <span className={'dot ' + (health?.engine ? 'on' : 'warn')} />
              {health?.engine ? 'موتور آماده' : 'موتور آماده نیست'}
            </span>
            {health?.cameras_running > 0 && (
              <span className="pill">
                <span className="dot on" />
                {toFa(health.cameras_running)} دوربین فعال
              </span>
            )}
          </div>
        </div>

        <Routes>
          <Route path="/" element={<Dashboard />} />
          <Route path="/live" element={<Live />} />
          <Route path="/detections" element={<Detections />} />
          <Route path="/cameras" element={<Cameras />} />
          <Route path="/watchlist" element={<Watchlist />} />
          <Route path="/sandbox" element={<Sandbox />} />
          <Route path="/detection/:id" element={<DetectionDetail />} />
          <Route path="/settings" element={<Settings />} />
          <Route path="/gallery" element={<Gallery />} />
        </Routes>
      </main>
    </div>
  )
}
