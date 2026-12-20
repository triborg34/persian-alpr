import { useEffect, useState } from 'react'
import { NavLink, Route, Routes, useLocation } from 'react-router-dom'
import { api, wsUrl, toFa, clearToken, getToken } from './api'
import Dashboard from './pages/Dashboard.jsx'
import Live from './pages/Live.jsx'
import Detections from './pages/Detections.jsx'
import Cameras from './pages/Cameras.jsx'
import Watchlist from './pages/Watchlist.jsx'
import Sandbox from './pages/Sandbox.jsx'
import DetectionDetail from './pages/DetectionDetail.jsx'
import Settings from './pages/Settings.jsx'
import Gallery from './pages/Gallery.jsx'
import Login from './pages/Login.jsx'
import Users from './pages/Users.jsx'
import Notifications from './components/Notifications.jsx'
import Dev from './pages/Dev.jsx'

const NAV = [
  { to: '/', label: 'داشبورد', icon: '▤' },
  { to: '/live', label: 'پایش زنده', icon: '◉' },
  { to: '/gallery', label: 'گالری قاب کامل', icon: '▦' },
  { to: '/detections', label: 'تاریخچه تردد', icon: '≡' },
  { to: '/cameras', label: 'دوربین‌ها', icon: '⛶', admin: true },
  { to: '/watchlist', label: 'لیست سفید / سیاه', icon: '⚑', admin: true },
  { to: '/sandbox', label: 'آزمایش تصویر', icon: '⇪', admin: true },
  { to: '/users', label: 'کاربران', icon: '☰', admin: true },
  { to: '/settings', label: 'تنظیمات', icon: '⚙', admin: true },
]

// An operator is a viewer: these pages, and nothing that configures the site.
const OPERATOR_PATHS = ['/', '/live', '/gallery', '/detections']


const TITLES = {
  '/': ['داشبورد', 'نمای کلی تردد و وضعیت سامانه'],
  '/live': ['پایش زنده', 'جریان تصویر دوربین‌ها همراه با کادر تشخیص'],
  '/detections': ['تاریخچه تردد', 'جست‌وجو، فیلتر و خروجی CSV'],
  '/cameras': ['مدیریت دوربین‌ها', 'افزودن RTSP، HTTP، وبکم یا فایل ویدئویی'],
  '/watchlist': ['لیست سفید و سیاه', 'پلاک‌های مجاز و ممنوع برای هشدار آنی'],
  '/sandbox': ['آزمایش تصویر', 'بارگذاری عکس و بررسی خروجی موتور تشخیص'],
  '/users': ['کاربران سامانه', 'افزودن کاربر، نقش‌ها و رمزها'],
  '/settings': ['تنظیمات', 'آستانه‌های تشخیص پلاک و حروف، و رفتار ثبت تردد'],
  '/gallery': ['گالری قاب کامل', 'همه تصاویر کامل لحظه تشخیص در یک نگاه'],
}

const titleFor = (path) =>
  TITLES[path] ||
  (path.startsWith('/detection/') ? ['جزئیات پلاک', 'تصویر کامل لحظه تشخیص و اطلاعات تکمیلی'] : TITLES['/'])

export default function App() {
  const loc = useLocation()

  // /dev is a separate console with its own password (backend/devtools.py): it
  // must not wait for — or share — the normal sign-in session.
  if (loc.pathname === '/dev' || loc.pathname.startsWith('/dev/')) return <Dev />
  const [health, setHealth] = useState(null)
  const [live, setLive] = useState(false)
  // undefined = still checking, null = signed out, object = signed in
  const [me, setMe] = useState(undefined)

  const checkSession = () => {
    if (!getToken()) {
      setMe(null)
      return
    }
    api.me()
      .then((r) => setMe(r?.user || null))
      .catch(() => setMe(null))
  }

  useEffect(() => {
    checkSession()
    // any 401 clears the session and drops the user back on the login page
    const onExpired = () => setMe(null)
    window.addEventListener('auth:expired', onExpired)
    return () => window.removeEventListener('auth:expired', onExpired)
  }, [])

  const logout = () => {
    api.logout().catch(() => {})
    clearToken()
    setMe(null)
  }

  useEffect(() => {
    api.health().then(setHealth).catch(() => setHealth(null))
    const t = setInterval(() => api.health().then(setHealth).catch(() => {}), 15000)
    return () => clearInterval(t)
  }, [])

  useEffect(() => {
    // no socket until the session is known: the handshake carries the token
    if (!me) return undefined
    let ws
    let retry
    const connect = () => {
      ws = new WebSocket(wsUrl())
      ws.onopen = () => setLive(true)
      // one socket for the whole shell, re-broadcast as a DOM event so any
      // component (the alert bell, future panels) can listen without opening
      // its own connection.
      ws.onmessage = (ev) => {
        try {
          window.dispatchEvent(new CustomEvent('alpr:ws', { detail: JSON.parse(ev.data) }))
        } catch {
          /* not JSON, ignore */
        }
      }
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
  }, [me])

  if (me === undefined) {
    return (
      <div className="login-wrap">
        <div className="muted">در حال بررسی نشست…</div>
      </div>
    )
  }
  if (!me) return <Login onLogin={setMe} />

  const isAdmin = me.role === 'admin'
  // The page heading follows the page that actually renders: an operator who
  // types /settings gets the dashboard, so the header must not say تنظیمات.
  const shownPath =
    isAdmin || OPERATOR_PATHS.includes(loc.pathname) || loc.pathname.startsWith('/detection/')
      ? loc.pathname
      : '/'
  const [title, sub] = titleFor(shownPath)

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
        {NAV.filter((n) => !n.admin || isAdmin).map((n) => (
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
          <div className="who">
            <div>
              <div style={{ color: 'var(--text)' }}>{me.display_name || me.username}</div>
              <div className="muted" style={{ fontSize: 11 }}>
                {me.role === 'admin' ? 'مدیر سامانه' : 'اپراتور'}
              </div>
            </div>
            <button className="btn sm" onClick={logout}>خروج</button>
          </div>
        </div>
      </aside>

      <main className="main">
        <div className="topbar">
          <div>
            <h1 className="page-title">{title}</h1>
            <div className="page-sub">{sub}</div>
          </div>
          <div className="row" style={{ gap: 8 }}>
            <Notifications />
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
          <Route path="/live" element={<Live canManage={isAdmin} />} />
          <Route path="/detections" element={<Detections />} />
          <Route path="/detection/:id" element={<DetectionDetail />} />
          <Route path="/gallery" element={<Gallery />} />
          {isAdmin && <Route path="/cameras" element={<Cameras />} />}
          {isAdmin && <Route path="/watchlist" element={<Watchlist />} />}
          {isAdmin && <Route path="/sandbox" element={<Sandbox />} />}
          {isAdmin && <Route path="/settings" element={<Settings />} />}
          {isAdmin && <Route path="/users" element={<Users me={me} />} />}
          {/* an operator who types another address gets the dashboard, not a 403 page */}
          <Route path="*" element={<Dashboard />} />
        </Routes>
      </main>
    </div>
  )
}
