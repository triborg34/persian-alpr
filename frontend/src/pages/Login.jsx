import { useEffect, useState } from 'react'
import { api, setToken } from '../api'

/**
 * Sign in — or, on a brand-new install, create the first admin.
 *
 * The setup form only appears while the server has no account at all
 * (/api/auth/status -> setup_required), so nobody can walk in later and make
 * themselves an administrator.
 */
export default function Login({ onLogin }) {
  const [mode, setMode] = useState('login') // login | setup
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [password2, setPassword2] = useState('')
  const [displayName, setDisplayName] = useState('')
  const [remember, setRemember] = useState(false)
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    api
      .authStatus()
      .then((s) => {
        if (s?.setup_required) setMode('setup')
      })
      .catch(() => {})
  }, [])

  const submit = async (e) => {
    e.preventDefault()
    setErr('')
    if (!username.trim()) return setErr('نام کاربری را وارد کنید')
    if (!password) return setErr('رمز عبور را وارد کنید')
    if (mode === 'setup') {
      if (password.length < 8) return setErr('رمز عبور باید حداقل ۸ کاراکتر باشد')
      if (password !== password2) return setErr('دو رمز با هم یکی نیستند')
    }
    setBusy(true)
    try {
      const res =
        mode === 'setup'
          ? await api.setupAdmin(username.trim(), password, displayName.trim(), remember)
          : await api.login(username.trim(), password, remember)
      setToken(res.token)
      onLogin(res.user)
    } catch (e2) {
      setErr(e2.message || 'ورود انجام نشد')
    } finally {
      setBusy(false)
    }
  }

  return (
    <div className="login-wrap">
      <form className="card login-card" onSubmit={submit}>
        <div className="login-brand">
          <div className="brand-mark">پ</div>
          <div>
            <div className="brand-title">پلاک‌خوان فارسی</div>
            <div className="brand-sub">Persian ANPR · v1.0</div>
          </div>
        </div>

        <div className="login-title">{mode === 'setup' ? 'راه‌اندازی اولیه' : 'ورود به سامانه'}</div>
        <div className="login-sub">
          {mode === 'setup'
            ? 'هنوز هیچ کاربری ثبت نشده است؛ حساب مدیر سامانه را بسازید.'
            : 'برای دیدن داشبورد و تاریخچه تردد وارد شوید.'}
        </div>

        <div className="field">
          <label>نام کاربری</label>
          <input
            className="input"
            value={username}
            onChange={(e) => setUsername(e.target.value)}
            autoComplete="username"
            autoFocus
            dir="ltr"
          />
        </div>

        {mode === 'setup' && (
          <div className="field">
            <label>نام و نام خانوادگی</label>
            <input className="input" value={displayName} onChange={(e) => setDisplayName(e.target.value)} />
          </div>
        )}

        <div className="field">
          <label>رمز عبور</label>
          <input
            className="input"
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            autoComplete={mode === 'setup' ? 'new-password' : 'current-password'}
            dir="ltr"
          />
        </div>

        {mode === 'setup' && (
          <div className="field">
            <label>تکرار رمز عبور</label>
            <input
              className="input"
              type="password"
              value={password2}
              onChange={(e) => setPassword2(e.target.value)}
              autoComplete="new-password"
              dir="ltr"
            />
          </div>
        )}

        {err && <div className="err">{err}</div>}

        <label className="remember">
          <input type="checkbox" checked={remember} onChange={(e) => setRemember(e.target.checked)} />
          <span>
            مرا به خاطر بسپار
            <span className="hint"> روی این دستگاه تا ۳۰ روز وارد می‌مانید (بدون آن: ۱۲ ساعت)</span>
          </span>
        </label>

        <button className="btn primary" type="submit" disabled={busy} style={{ marginTop: 6 }}>
          {busy ? 'در حال بررسی…' : mode === 'setup' ? 'ساخت مدیر و ورود' : 'ورود'}
        </button>

        <div className="hint" style={{ marginTop: 4 }}>
          {mode === 'setup'
            ? 'این حساب مدیر سامانه است: کاربران، دوربین‌ها و تنظیمات را مدیریت می‌کند.'
            : 'اگر رمز را فراموش کرده‌اید، از مدیر سامانه بخواهید رمز تازه بگذارد.'}
        </div>
      </form>
    </div>
  )
}
