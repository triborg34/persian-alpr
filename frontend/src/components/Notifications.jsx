import { useCallback, useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api, fmtTime, toFa } from '../api'

const MUTE_KEY = 'alpr.alarm.muted'
const DESKTOP_KEY = 'alpr.notify.desktop'
const TOAST_MS = 9000
const RING_MS = 6000
const POLL_MS = 20000   // safety net: the websocket may sit behind a proxy that drops idle frames

/**
 * The alert bell: white/black list hits from the websocket, an unread counter,
 * and the alarm sound for blacklisted plates.
 *
 * Alerts are produced by the server (backend/notify.py) and also stored there,
 * so the list survives a page reload; the websocket only carries the new ones.
 * `data.alarm` is the server's decision (setting «آژیر برای پلاک لیست سیاه»),
 * while the local mute button only silences *this* browser.
 */
export default function Notifications() {
  const nav = useNavigate()
  const [items, setItems] = useState([])
  const [unseen, setUnseen] = useState(0)
  const [open, setOpen] = useState(false)
  const [toasts, setToasts] = useState([])
  const [muted, setMuted] = useState(() => localStorage.getItem(MUTE_KEY) === '1')
  const [desktop, setDesktop] = useState(
    () => localStorage.getItem(DESKTOP_KEY) === '1' && typeof Notification !== 'undefined',
  )
  const [needsGesture, setNeedsGesture] = useState(false)
  const [deskHint, setDeskHint] = useState('')
  const audioRef = useRef(null)
  const ringTimer = useRef(null)
  const seenIds = useRef(new Set())

  // -------------------------------------------------------------- alarm sound
  const stopRing = useCallback(() => {
    clearTimeout(ringTimer.current)
    const a = audioRef.current
    if (a) {
      a.pause()
      try {
        a.currentTime = 0
      } catch {
        /* before metadata, harmless */
      }
    }
  }, [])

  const ring = useCallback(() => {
    if (muted) return
    if (!audioRef.current) {
      const a = new Audio(api.authUrl('/api/alarm.mp3'))
      a.loop = true
      a.preload = 'auto'
      audioRef.current = a
    }
    stopRing()
    const p = audioRef.current.play()
    if (p && typeof p.catch === 'function') {
      p.then(() => {
        setNeedsGesture(false)
        ringTimer.current = setTimeout(stopRing, RING_MS)
      }).catch(() => setNeedsGesture(true))
    }
  }, [muted, stopRing])

  // A click anywhere unlocks audio in browsers that block it until a gesture.
  useEffect(() => {
    const unlock = () => setNeedsGesture(false)
    window.addEventListener('pointerdown', unlock)
    return () => window.removeEventListener('pointerdown', unlock)
  }, [])

  // ------------------------------------------------- OS notification (desktop)
  /** Also raise a system notification, so an alert is seen outside the tab. */
  const showDesktop = useCallback(
    (n) => {
      if (!desktop || !n || typeof Notification === 'undefined') return
      if (Notification.permission !== 'granted') return
      const black = n.list_type === 'blacklist'
      try {
        const note = new Notification(black ? '⛔ پلاک لیست سیاه' : '✅ پلاک لیست سفید', {
          body:
            [n.plate_display || n.plate, n.person, n.camera_name].filter(Boolean).join(' · ') || '—',
          tag: `alpr-${n.plate || ''}-${n.ts || ''}`,
          dir: 'rtl',
          lang: 'fa',
          silent: true, // the mp3 alarm is the sound, not a second beep
        })
        note.onclick = () => {
          window.focus()
          if (n.detection_id) nav(`/detection/${n.detection_id}`)
          note.close()
        }
      } catch {
        /* some browsers only allow service-worker notifications; the toast still shows */
      }
    },
    [desktop, nav],
  )

  const toggleDesktop = async () => {
    const next = !desktop
    if (next && typeof Notification !== 'undefined' && Notification.permission !== 'granted') {
      try {
        const p = await Notification.requestPermission()
        if (p !== 'granted') setDeskHint('مرورگر اجازه اعلان نداد؛ از تنظیمات سایت اجازه دهید.')
        else setDeskHint('')
      } catch {
        setDeskHint('این مرورگر اعلان دسکتاپ را پشتیبانی نمی‌کند.')
      }
    }
    if (next && typeof Notification === 'undefined') setDeskHint('این مرورگر اعلان دسکتاپ را پشتیبانی نمی‌کند.')
    setDesktop(next)
    localStorage.setItem(DESKTOP_KEY, next ? '1' : '0')
  }

  /** Fire a real alert from the server so the operator can see/hear it now. */
  const testAlert = async () => {
    try {
      const r = await api.testNotification('blacklist')
      const n = r.sent || {}
      showDesktop(n)
      if (n.alarm) ring()
      // the websocket normally shows this within milliseconds; drop in a local
      // copy only when it did not, so the button never paints two toasts
      setTimeout(() => {
        setToasts((t) =>
          t.some((x) => x.data?.ts === n.ts && x.data?.plate === n.plate)
            ? t
            : [...t, { key: `t${Date.now()}`, kind: n.list_type || 'blacklist', data: n }].slice(-4),
        )
      }, 1200)
    } catch (e) {
      setDeskHint(e.message)
    }
  }

  useEffect(() => () => stopRing(), [stopRing])

  // ---------------------------------------------------------------- load + live
  const load = useCallback(() => {
    api
      .notifications(60)
      .then((r) => {
        setItems(r.items || [])
        setUnseen(r.unseen || 0)
        ;(r.items || []).forEach((n) => n.id && seenIds.current.add(n.id))
      })
      .catch(() => {})
  }, [])

  useEffect(() => {
    load()
    const onRefresh = () => load()
    window.addEventListener('alpr:notifications', onRefresh)
    return () => window.removeEventListener('alpr:notifications', onRefresh)
  }, [load])

  useEffect(() => {
    const onWs = (ev) => {
      const msg = ev.detail
      if (!msg) return

      if (msg.type === 'notify') {
        const n = msg.data || {}
        setItems((list) => [n, ...list].slice(0, 200))
        if (n.id && !seenIds.current.has(n.id)) {
          seenIds.current.add(n.id)
          setUnseen((u) => u + 1)
        }
        setToasts((t) => [...t, { key: `n${Date.now()}-${Math.random()}`, kind: n.list_type, data: n }].slice(-4))
        showDesktop(n)
        if (n.alarm) ring()
        return
      }

      // the gate is hardware: an unreachable relay must be visible, not silent
      if (msg.type === 'gate' && msg.data && msg.data.ok === false) {
        setToasts((t) => [...t, { key: `g${Date.now()}`, kind: 'gate', data: msg.data }].slice(-4))
      }
    }
    window.addEventListener('alpr:ws', onWs)
    return () => window.removeEventListener('alpr:ws', onWs)
  }, [ring, showDesktop])

  // Polling fallback: if the socket is down (proxy, sleep, flaky link) the alert
  // would otherwise be invisible until the next reload.
  useEffect(() => {
    const tick = () => {
      api
        .notifications(60)
        .then((r) => {
          const items = r.items || []
          const fresh = items.filter((n) => n.id && !seenIds.current.has(n.id))
          if (!fresh.length) {
            setUnseen(r.unseen || 0)
            return
          }
          fresh.forEach((n) => seenIds.current.add(n.id))
          setItems(items)
          setUnseen(r.unseen || 0)
          fresh.slice(0, 3).forEach((n) => {
            setToasts((t) => [...t, { key: `p${n.id}`, kind: n.list_type, data: n }].slice(-4))
            showDesktop(n)
            if (n.alarm) ring()
          })
        })
        .catch(() => {})
    }
    const id = setInterval(tick, POLL_MS)
    return () => clearInterval(id)
  }, [ring, showDesktop])

  // toasts retire on their own
  useEffect(() => {
    if (!toasts.length) return undefined
    const t = setTimeout(() => setToasts((list) => list.slice(1)), TOAST_MS)
    return () => clearTimeout(t)
  }, [toasts])

  const markSeen = () => {
    api
      .seenNotifications()
      .then((r) => setUnseen(r.unseen || 0))
      .catch(() => {})
  }

  const openPanel = () => {
    setOpen((o) => !o)
    if (!open && unseen) markSeen()
  }

  const toggleMute = () => {
    const next = !muted
    setMuted(next)
    localStorage.setItem(MUTE_KEY, next ? '1' : '0')
    if (next) stopRing()
  }

  const clearAll = () => {
    api
      .clearNotifications()
      .then(() => {
        setItems([])
        setUnseen(0)
      })
      .catch(() => {})
  }

  const goto = (n) => {
    setOpen(false)
    if (n.detection_id) nav(`/detection/${n.detection_id}`)
  }

  return (
    <>
      <div className="noti-wrap">
        <button
          type="button"
          className={'noti-btn' + (unseen ? ' hot' : '')}
          onClick={openPanel}
          title="اعلان‌های لیست سفید و سیاه"
        >
          <span className="noti-bell">🔔</span>
          {unseen > 0 && <span className="noti-count">{toFa(unseen > 99 ? 99 : unseen)}</span>}
          {muted && <span className="noti-mute-dot" title="صدا خاموش است" />}
        </button>

        {open && (
          <>
            <div className="noti-backdrop" onClick={() => setOpen(false)} />
            <div className="noti-panel">
              <div className="spread" style={{ marginBottom: 8 }}>
                <div className="section-title" style={{ fontSize: 13 }}>
                  اعلان‌ها
                  {unseen > 0 && <span className="tag red" style={{ marginInlineStart: 8 }}>{toFa(unseen)} جدید</span>}
                </div>
                <div className="row" style={{ gap: 6, flexWrap: 'wrap' }}>
                  <button className="btn sm" onClick={testAlert} title="یک اعلان آزمایشی از سرور">
                    تست اعلان
                  </button>
                  <button className="btn sm" onClick={toggleDesktop}>
                    {desktop ? 'اعلان دسکتاپ: روشن' : 'اعلان دسکتاپ: خاموش'}
                  </button>
                  <button className="btn sm" onClick={toggleMute}>
                    {muted ? 'روشن کردن صدا' : 'خاموش کردن صدا'}
                  </button>
                  {items.length > 0 && (
                    <button className="btn sm" onClick={clearAll}>پاک کردن</button>
                  )}
                </div>
              </div>

              {deskHint && (
                <div className="noti-gate-hint" onClick={() => setDeskHint('')}>{deskHint}</div>
              )}

              {needsGesture && !muted && (
                <div className="noti-gate-hint" onClick={() => ring()}>
                  برای پخش آژیر روی این نوار کلیک کنید (مرورگر صدا را تا اولین کلیک مسدود می‌کند)
                </div>
              )}

              {items.length === 0 ? (
                <div className="empty" style={{ padding: 18 }}>هنوز اعلانی ثبت نشده است</div>
              ) : (
                <div className="noti-list">
                  {items.map((n, i) => (
                    <div
                      key={n.id || `${n.ts}-${i}`}
                      className={'noti-item ' + (n.list_type === 'blacklist' ? 'bad' : 'good')}
                      onClick={() => goto(n)}
                      role="button"
                      tabIndex={0}
                      onKeyDown={(e) => e.key === 'Enter' && goto(n)}
                    >
                      <div className="noti-plate">{n.plate_display || n.plate}</div>
                      <div className="noti-meta">
                        <span className={'tag ' + (n.list_type === 'blacklist' ? 'red' : 'green')}>
                          {n.list_type === 'blacklist' ? 'لیست سیاه' : 'لیست سفید'}
                        </span>
                        {!!n.gate && <span className="tag tl">گیت باز شد</span>}
                        {!!n.alarm && <span className="tag amber">آژیر</span>}
                        <span className="muted">{n.camera_name || 'بارگذاری تصویر'}</span>
                        <span className="muted">· {fmtTime(n.ts)}</span>
                      </div>
                      {(n.person || n.vehicle) && (
                        <div className="noti-who">{[n.person, n.vehicle].filter(Boolean).join(' · ')}</div>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          </>
        )}
      </div>

      <div className="toasts">
        {toasts.map((t, i) => (
          <div
            key={t.key}
            className={
              'toast ' +
              (t.kind === 'blacklist' ? 'bad' : t.kind === 'gate' ? 'warn' : 'good')
            }
            style={{ bottom: 16 + i * 84 }}
            onClick={() => {
              setToasts((list) => list.filter((x) => x.key !== t.key))
              if (t.data?.detection_id) nav(`/detection/${t.data.detection_id}`)
            }}
          >
            <div className="toast-title">
              {t.kind === 'gate'
                ? 'گیت باز نشد'
                : t.kind === 'blacklist'
                  ? '⛔ پلاک لیست سیاه'
                  : '✅ پلاک لیست سفید'}
            </div>
            <div className="toast-plate">{t.data?.plate_display || t.data?.plate || '—'}</div>
            <div className="toast-meta">
              {t.kind === 'gate'
                ? t.data?.error || 'خطای ارتباط با رله'
                : [t.data?.person, t.data?.camera_name].filter(Boolean).join(' · ') || '—'}
            </div>
            {!!t.data?.gate && t.kind !== 'gate' && <div className="toast-meta">🚧 گیت باز شد</div>}
          </div>
        ))}
      </div>
    </>
  )
}
