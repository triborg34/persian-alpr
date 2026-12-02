import { useEffect, useState } from 'react'
import { api, toFa, setToken } from '../api'

const ROLE_LABEL = { admin: 'مدیر', operator: 'اپراتور' }
const BLANK = { username: '', password: '', display_name: '', role: 'operator' }

/**
 * کاربران سامانه (فقط مدیر).
 *
 * Two roles: مدیر may change settings, cameras and users; اپراتور may look at
 * the dashboard, the history and the watchlist and run the image test, but
 * cannot change how the system is configured.
 */
export default function Users({ me }) {
  const [users, setUsers] = useState([])
  const [form, setForm] = useState(null)
  const [err, setErr] = useState('')
  const [msg, setMsg] = useState('')
  const [busy, setBusy] = useState(false)
  // own password
  const [pw, setPw] = useState({ current: '', password: '', repeat: '' })
  const [pwErr, setPwErr] = useState('')
  const [pwMsg, setPwMsg] = useState('')

  const load = () => api.users().then(setUsers).catch((e) => setErr(e.message))
  useEffect(() => { load() }, [])

  const open = () => { setForm({ ...BLANK }); setErr(''); setMsg('') }

  const save = async () => {
    setErr('')
    if (!form.username.trim()) return setErr('نام کاربری را وارد کنید')
    if (form.password.length < 8) return setErr('رمز عبور باید حداقل ۸ کاراکتر باشد')
    setBusy(true)
    try {
      await api.addUser({ ...form, username: form.username.trim() })
      setMsg(`کاربر «${form.username}» ساخته شد`)
      setForm(null)
      load()
    } catch (e) {
      setErr(e.message)
    } finally {
      setBusy(false)
    }
  }

  const patch = async (u, body, note) => {
    setErr(''); setMsg('')
    try {
      await api.updateUser(u.id, body)
      setMsg(note)
      load()
    } catch (e) {
      setErr(e.message)
    }
  }

  const resetPassword = async (u) => {
    const next = window.prompt(`رمز تازه برای «${u.username}» (حداقل ۸ کاراکتر):`)
    if (!next) return
    await patch(u, { password: next }, `رمز «${u.username}» عوض شد؛ نشست‌های قبلی‌اش بسته شد`)
  }

  const remove = async (u) => {
    if (!window.confirm(`کاربر «${u.username}» حذف شود؟ این کار برگشت‌پذیر نیست.`)) return
    setErr(''); setMsg('')
    try {
      await api.deleteUser(u.id)
      setMsg(`کاربر «${u.username}» حذف شد`)
      load()
    } catch (e) {
      setErr(e.message)
    }
  }

  const changeOwnPassword = async (e) => {
    e.preventDefault()
    setPwErr(''); setPwMsg('')
    if (pw.password.length < 8) return setPwErr('رمز تازه باید حداقل ۸ کاراکتر باشد')
    if (pw.password !== pw.repeat) return setPwErr('دو رمز با هم یکی نیستند')
    try {
      const res = await api.changePassword(pw.current, pw.password)
      // the server hands back a fresh session because the old one is now void
      if (res?.token) setToken(res.token)
      setPw({ current: '', password: '', repeat: '' })
      setPwMsg('رمز عوض شد؛ سایر دستگاه‌های شما باید دوباره وارد شوند')
    } catch (e2) {
      setPwErr(e2.message)
    }
  }

  return (
    <>
      <div className="card" style={{ marginBottom: 14 }}>
        <div className="row" style={{ justifyContent: 'space-between', alignItems: 'center' }}>
          <div>
            <b>کاربران سامانه</b>
            <div className="hint">هر کاربر نام و رمز خودش را دارد؛ رمزها هش‌شده ذخیره می‌شوند.</div>
          </div>
          <button className="btn primary sm" onClick={open}>افزودن کاربر</button>
        </div>

        {err && <div className="err" style={{ marginTop: 10 }}>{err}</div>}
        {msg && <div className="ok" style={{ marginTop: 10 }}>{msg}</div>}

        <div className="table-wrap" style={{ marginTop: 12 }}>
          <table>
            <thead>
              <tr>
                <th>نام کاربری</th>
                <th>نام</th>
                <th>نقش</th>
                <th>وضعیت</th>
                <th>آخرین ورود</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {users.map((u) => (
                <tr key={u.id}>
                  <td className="mono" dir="ltr">{u.username}{u.id === me?.id && <span className="muted"> (شما)</span>}</td>
                  <td>{u.display_name || '—'}</td>
                  <td>
                    <select
                      className="input"
                      value={u.role}
                      disabled={u.id === me?.id}
                      onChange={(e) => patch(u, { role: e.target.value }, `نقش «${u.username}» عوض شد`)}
                      style={{ padding: '4px 8px' }}
                    >
                      <option value="admin">{ROLE_LABEL.admin}</option>
                      <option value="operator">{ROLE_LABEL.operator}</option>
                    </select>
                  </td>
                  <td>
                    <span className={'pill ' + (u.active ? '' : 'off')}>
                      <span className={'dot ' + (u.active ? 'on' : 'off')} />
                      {u.active ? 'فعال' : 'غیرفعال'}
                    </span>
                  </td>
                  <td className="muted">{u.last_login ? toFa(u.last_login.replace('T', ' ')) : '—'}</td>
                  <td>
                    <div className="row" style={{ gap: 6, justifyContent: 'flex-end' }}>
                      <button className="btn sm" onClick={() => resetPassword(u)}>رمز تازه</button>
                      <button
                        className="btn sm"
                        disabled={u.id === me?.id}
                        onClick={() => patch(u, { active: !u.active }, `وضعیت «${u.username}» عوض شد`)}
                      >
                        {u.active ? 'غیرفعال' : 'فعال'}
                      </button>
                      <button className="btn sm danger" disabled={u.id === me?.id} onClick={() => remove(u)}>
                        حذف
                      </button>
                    </div>
                  </td>
                </tr>
              ))}
              {!users.length && (
                <tr><td colSpan={6} className="muted">کاربری ثبت نشده است.</td></tr>
              )}
            </tbody>
          </table>
        </div>
      </div>

      <form className="card" onSubmit={changeOwnPassword} style={{ maxWidth: 460 }}>
        <b>تغییر رمز خودم</b>
        <div className="hint" style={{ marginBottom: 10 }}>پس از تغییر، دستگاه‌های دیگرتان باید دوباره وارد شوند.</div>
        <div className="field" style={{ marginBottom: 10 }}>
          <label>رمز فعلی</label>
          <input className="input" type="password" dir="ltr" value={pw.current}
                 onChange={(e) => setPw({ ...pw, current: e.target.value })} autoComplete="current-password" />
        </div>
        <div className="field" style={{ marginBottom: 10 }}>
          <label>رمز تازه</label>
          <input className="input" type="password" dir="ltr" value={pw.password}
                 onChange={(e) => setPw({ ...pw, password: e.target.value })} autoComplete="new-password" />
        </div>
        <div className="field" style={{ marginBottom: 10 }}>
          <label>تکرار رمز تازه</label>
          <input className="input" type="password" dir="ltr" value={pw.repeat}
                 onChange={(e) => setPw({ ...pw, repeat: e.target.value })} autoComplete="new-password" />
        </div>
        {pwErr && <div className="err">{pwErr}</div>}
        {pwMsg && <div className="ok">{pwMsg}</div>}
        <button className="btn primary" type="submit" style={{ marginTop: 6 }}>ذخیره رمز</button>
      </form>

      {form && (
        <div className="modal-bg" onClick={(e) => e.target === e.currentTarget && setForm(null)}>
          <div className="modal">
            <h3 style={{ marginTop: 0 }}>افزودن کاربر</h3>
            {err && <div className="err">{err}</div>}
            <div className="field">
              <label>نام کاربری</label>
              <input className="input" dir="ltr" value={form.username}
                     onChange={(e) => setForm({ ...form, username: e.target.value })} autoFocus />
            </div>
            <div className="field" style={{ marginTop: 10 }}>
              <label>نام و نام خانوادگی</label>
              <input className="input" value={form.display_name}
                     onChange={(e) => setForm({ ...form, display_name: e.target.value })} />
            </div>
            <div className="field" style={{ marginTop: 10 }}>
              <label>رمز عبور (حداقل ۸ کاراکتر)</label>
              <input className="input" type="password" dir="ltr" value={form.password}
                     onChange={(e) => setForm({ ...form, password: e.target.value })} />
            </div>
            <div className="field" style={{ marginTop: 10 }}>
              <label>نقش</label>
              <select className="input" value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })}>
                <option value="operator">اپراتور — دیدن تاریخچه و لیست‌ها</option>
                <option value="admin">مدیر — همه‌چیز، از جمله کاربران و تنظیمات</option>
              </select>
            </div>
            <div className="row" style={{ justifyContent: 'flex-end', gap: 8, marginTop: 16 }}>
              <button className="btn" onClick={() => setForm(null)}>انصراف</button>
              <button className="btn primary" onClick={save} disabled={busy}>ساخت کاربر</button>
            </div>
          </div>
        </div>
      )}
    </>
  )
}
