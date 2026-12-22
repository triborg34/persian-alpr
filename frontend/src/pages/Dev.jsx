import { useCallback, useEffect, useMemo, useState } from 'react'
import { devApi, getDevToken, setDevToken, clearDevToken, toFa } from '../api'

const TABS = [
  { id: 'tables', label: 'جداول', icon: '▤' },
  { id: 'sql', label: 'SQL', icon: '⌨' },
  { id: 'backup', label: 'پشتیبان‌گیری', icon: '⤓' },
  { id: 'info', label: 'اطلاعات', icon: 'ⓘ' },
]

const fmtBytes = (n) => {
  const v = Number(n) || 0
  if (v > 1024 * 1024 * 1024) return `${toFa((v / 1024 / 1024 / 1024).toFixed(2))} GB`
  if (v > 1024 * 1024) return `${toFa((v / 1024 / 1024).toFixed(1))} MB`
  if (v > 1024) return `${toFa((v / 1024).toFixed(1))} KB`
  return `${toFa(v)} B`
}

const jsonText = (v) => {
  if (v === null) return 'null'
  if (typeof v === 'string') return v
  try {
    return JSON.stringify(v)
  } catch {
    return String(v)
  }
}

const BOOL_NAME = /^(gate|alarm|seen|active|enabled|save_frames|is_.*|notify_.*|.*_enabled)$/i

/** How a column should be typed in the form: text, number or 0/1. */
function colKind(col) {
  const t = String(col?.type || '').toUpperCase()
  if (/BOOL/.test(t)) return 'bool'
  if (BOOL_NAME.test(col?.name || '') && !/TEXT/.test(t)) return 'bool'
  if (/INT|REAL|NUM|FLOA|DOUB|DEC/.test(t)) return 'number'
  return 'text'
}

function castValue(col, raw) {
  if (raw === undefined || raw === null || raw === '') return col?.required ? '' : null
  const kind = colKind(col)
  if (kind === 'bool') return String(raw) === '1' || String(raw).toLowerCase() === 'true' ? 1 : 0
  if (kind === 'number') {
    const n = Number(raw)
    return Number.isFinite(n) ? n : raw
  }
  return raw
}

/**
 * Row editor with two ways in:
 *  - «فیلد به فیلد»: one input per column of this table, typed by its SQL type
 *    (INTEGER -> number, BOOLEAN -> 0/1, text -> input, long values -> textarea).
 *    Default for a new row: fill what you need, leave the rest empty (= NULL).
 *  - «JSON خام»: the whole row as an object, for a value the form cannot express.
 * Switching modes keeps what has already been typed.
 */
function RowEditor({ row, columns, meta, onCancel, onSave, onDelete, title, initialError = '' }) {
  const cols = useMemo(
    () => (meta && meta.length ? meta.filter((c) => !c.pk) : (columns || []).map((name) => ({ name, type: '' }))),
    [meta, columns],
  )
  const start = row || {}
  const [mode, setMode] = useState('fields')
  const [values, setValues] = useState(() => {
    const out = {}
    for (const c of cols) {
      const v = start[c.name]
      out[c.name] = v === null || v === undefined ? '' : String(v)
    }
    return out
  })
  const [text, setText] = useState(
    Object.keys(start).length ? JSON.stringify(start, null, 2) : '{\n  \n}',
  )
  const [err, setErr] = useState(initialError)
  const [busy, setBusy] = useState(false)

  /** fields -> JSON */
  const toJson = () => {
    const out = {}
    for (const c of cols) {
      const v = castValue(c, values[c.name])
      if (v !== null) out[c.name] = v
    }
    setText(JSON.stringify(out, null, 2))
    setMode('json')
  }

  /** JSON -> fields (stays in JSON mode while the text is not valid) */
  const toFields = () => {
    try {
      const parsed = JSON.parse(text)
      if (parsed && typeof parsed === 'object' && !Array.isArray(parsed)) {
        const next = {}
        for (const c of cols) {
          const v = parsed[c.name]
          next[c.name] = v === null || v === undefined ? '' : String(v)
        }
        setValues(next)
        setErr('')
        setMode('fields')
        return
      }
      setErr('JSON باید یک آبجکت باشد')
    } catch (e) {
      setErr('JSON معتبر نیست: ' + e.message)
    }
  }

  const save = async () => {
    let payload
    if (mode === 'json') {
      try {
        payload = JSON.parse(text)
      } catch (e) {
        setErr('JSON معتبر نیست: ' + e.message)
        return
      }
      if (!payload || typeof payload !== 'object' || Array.isArray(payload)) {
        setErr('یک آبجکت JSON لازم است')
        return
      }
    } else {
      payload = {}
      for (const c of cols) {
        const v = castValue(c, values[c.name])
        if (v !== null) payload[c.name] = v
      }
      if (!Object.keys(payload).length) {
        setErr('حداقل یک فیلد را پر کنید')
        return
      }
    }
    delete payload.__rowid__
    setBusy(true)
    setErr('')
    try {
      await onSave(payload)
    } catch (e) {
      setErr(e.message)
      setBusy(false)
    }
  }

  return (
    <div className="dev-editor">
      <div className="spread">
        <div className="section-title" style={{ fontSize: 13 }}>{title}</div>
        <div className="row" style={{ gap: 4 }}>
          <button
            className={'btn sm' + (mode === 'fields' ? ' primary' : '')}
            onClick={() => (mode === 'json' ? toFields() : null)}
          >
            فیلد به فیلد
          </button>
          <button
            className={'btn sm' + (mode === 'json' ? ' primary' : '')}
            onClick={() => (mode === 'fields' ? toJson() : null)}
          >
            JSON خام
          </button>
        </div>
      </div>

      {mode === 'fields' ? (
        <div className="dev-fields">
          {cols.map((c) => {
            const kind = colKind(c)
            const long = kind === 'text' && String(values[c.name] || '').length > 48
            return (
              <label key={c.name} className={'dev-field' + (c.required ? ' req' : '')}>
                <span className="dev-field-name">
                  {c.name}
                  <span className="muted"> {kind === 'bool' ? 'BOOL' : kind === 'number' ? 'NUM' : c.type || 'TEXT'}</span>
                  {c.required && <span className="dev-req"> *</span>}
                </span>
                {kind === 'bool' ? (
                  <select
                    className="input"
                    value={values[c.name]}
                    onChange={(e) => setValues({ ...values, [c.name]: e.target.value })}
                  >
                    <option value="">NULL</option>
                    <option value="1">1 — بله</option>
                    <option value="0">0 — خیر</option>
                  </select>
                ) : long ? (
                  <textarea
                    className="input"
                    rows={3}
                    value={values[c.name]}
                    onChange={(e) => setValues({ ...values, [c.name]: e.target.value })}
                  />
                ) : (
                  <input
                    className="input"
                    type={kind === 'number' ? 'number' : 'text'}
                    value={values[c.name]}
                    placeholder={c.required ? 'الزامی' : 'خالی = NULL'}
                    onChange={(e) => setValues({ ...values, [c.name]: e.target.value })}
                  />
                )}
              </label>
            )
          })}
        </div>
      ) : (
        <textarea
          className="input dev-json"
          spellCheck={false}
          value={text}
          onChange={(e) => setText(e.target.value)}
        />
      )}

      {err && <div className="err">{err}</div>}
      <div className="row" style={{ gap: 6, marginTop: 8 }}>
        <button className="btn primary" onClick={save} disabled={busy}>ذخیره</button>
        <button className="btn" onClick={onCancel} disabled={busy}>انصراف</button>
        {onDelete && (
          <button className="btn danger" onClick={onDelete} disabled={busy}>حذف این ردیف</button>
        )}
        <span className="muted" style={{ fontSize: 11, marginInlineStart: 'auto' }}>
          {mode === 'fields' ? 'فیلدهای خالی ذخیره نمی‌شوند' : (columns || []).join(' · ')}
        </span>
      </div>
    </div>
  )
}

function TablesTab({ tables, onChanged }) {
  const [active, setActive] = useState(tables[0]?.name || '')
  const [data, setData] = useState(null)
  const [page, setPage] = useState(0)
  const [limit] = useState(25)
  const [edit, setEdit] = useState(null) // {mode:'edit'|'new', row}
  const [err, setErr] = useState('')
  const [msg, setMsg] = useState('')

  const table = tables.find((t) => t.name === active)

  const load = useCallback(() => {
    if (!active) return
    devApi
      .rows(active, limit, page * limit)
      .then(setData)
      .catch((e) => setErr(e.message))
  }, [active, limit, page])

  useEffect(() => {
    setEdit(null)
    setMsg('')
    load()
  }, [load])

  const after = (text) => {
    setMsg(text)
    setEdit(null)
    load()
    onChanged?.()
  }

  const remove = async (row) => {
    if (!window.confirm(`ردیف ${row.__rowid__} از «${active}» حذف شود؟`)) return
    try {
      await devApi.remove(active, row.__rowid__)
      after('ردیف حذف شد')
    } catch (e) {
      setErr(e.message)
    }
  }

  /** Copy a row. When a UNIQUE column blocks the copy, hand the values to the
   *  editor (with the reason at the top) instead of only reporting a failure. */
  const duplicate = async (row) => {
    setErr('')
    setMsg('')
    try {
      const r = await devApi.duplicate(active, row.__rowid__)
      after(`ردیف ${toFa(row.__rowid__)} تکثیر شد — شناسه جدید ${toFa(r.rowid)}`)
    } catch (e) {
      const values = { ...row }
      delete values.__rowid__
      for (const c of table?.columns || []) if (c.pk) delete values[c.name]
      setEdit({ mode: 'new', row: values, error: e.message, from: row.__rowid__ })
    }
  }

  const columns = data?.columns || []

  return (
    <>
      <div className="dev-tables">
        {tables.map((t) => (
          <button
            key={t.name}
            className={'dev-tab' + (t.name === active ? ' on' : '')}
            onClick={() => {
              setPage(0)
              setActive(t.name)
            }}
          >
            {t.name}
            <span className="muted"> {toFa(t.rows)}</span>
          </button>
        ))}
      </div>

      {err && <div className="err">{err}</div>}
      {msg && <div className="pill" style={{ color: 'var(--green)', marginBottom: 8 }}>{msg}</div>}

      <div className="spread" style={{ margin: '10px 0' }}>
        <div className="row" style={{ gap: 8 }}>
          <button className="btn primary sm" onClick={() => setEdit({ mode: 'new', row: tableDefaults(table), error: '' })}>
            + افزودن ردیف
          </button>
          <button
            className="btn sm"
            onClick={() => devApi.clear(active).then((r) => after(`${toFa(r.deleted)} ردیف پاک شد`)).catch((e) => setErr(e.message))}
          >
            خالی کردن جدول
          </button>
          <span className="muted" style={{ fontSize: 11.5 }}>
            {table ? `${table.columns.map((c) => c.name).join(' · ')}` : ''}
          </span>
        </div>
        <div className="row" style={{ gap: 6 }}>
          <button className="btn sm" disabled={page === 0} onClick={() => setPage((p) => p - 1)}>قبلی</button>
          <span className="pill">
            {toFa(Math.floor(page * limit) + 1)}–{toFa(Math.min((page + 1) * limit, data?.total || 0))} از {toFa(data?.total || 0)}
          </span>
          <button
            className="btn sm"
            disabled={!data || (page + 1) * limit >= data.total}
            onClick={() => setPage((p) => p + 1)}
          >
            بعدی
          </button>
        </div>
      </div>

      {edit && (
        <RowEditor
          title={
            edit.mode === 'edit'
              ? `ویرایش ردیف ${edit.row.__rowid__} در «${active}»`
              : edit.from
                ? `تکثیر ردیف ${edit.from} در «${active}» — قبل از ذخیره تغییر دهید`
                : `ردیف جدید در «${active}»`
          }
          row={edit.row || tableDefaults(table)}
          columns={columns}
          meta={table?.columns || []}
          initialError={edit.error || ''}
          onCancel={() => setEdit(null)}
          onSave={async (values) => {
            if (edit.mode === 'new' || !edit.row?.__rowid__) {
              const r = await devApi.insert(active, values)
              after(`ردیف با شناسه ${toFa(r.rowid)} درج شد`)
            } else {
              const r = await devApi.update(active, edit.row.__rowid__, values)
              after(`${toFa(r.updated)} ردیف ویرایش شد`)
            }
          }}
          onDelete={edit.mode === 'edit' ? () => remove(edit.row) : null}
        />
      )}

      <div className="table-wrap" style={{ maxHeight: 460, overflow: 'auto' }}>
        <table className="table dev-table">
          <thead>
            <tr>
              <th>rowid</th>
              {columns.map((c) => (
                <th key={c}>{c}</th>
              ))}
              <th />
            </tr>
          </thead>
          <tbody>
            {(data?.rows || []).map((row) => (
              <tr key={row.__rowid__}>
                <td className="mono muted">{toFa(row.__rowid__)}</td>
                {columns.map((c) => (
                  <td key={c} className="mono" title={jsonText(row[c])}>
                    {String(jsonText(row[c])).slice(0, 60)}
                  </td>
                ))}
                <td>
                  <div className="row" style={{ gap: 4 }}>
                    <button className="btn sm" onClick={() => setEdit({ mode: 'edit', row })}>ویرایش</button>
                    <button className="btn sm" onClick={() => duplicate(row)}>تکثیر</button>
                    <button className="btn sm danger" onClick={() => remove(row)}>حذف</button>
                  </div>
                </td>
              </tr>
            ))}
            {data && data.rows.length === 0 && (
              <tr>
                <td colSpan={columns.length + 2} className="empty">این جدول خالی است</td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </>
  )
}

/**
 * A starting row for the JSON editor: every column except an integer primary
 * key (SQLite fills that itself), with a timestamp prefilled for required
 * `ts` / `created_at` columns so the first save does not bounce on NOT NULL.
 */
function tableDefaults(table) {
  const out = {}
  const now = new Date().toISOString().slice(0, 19)
  for (const c of table?.columns || []) {
    if (c.pk) continue
    if (/^(ts|created_at|updated_at|last_login)$/i.test(c.name)) out[c.name] = now
    else if (c.required) out[c.name] = /INT|REAL|NUM/i.test(c.type || '') ? 0 : ''
    else out[c.name] = null
  }
  return out
}

function SqlTab({ onChanged }) {
  const [sql, setSql] = useState('SELECT id, ts, plate, list_match FROM detections ORDER BY id DESC LIMIT 20')
  const [res, setRes] = useState(null)
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)

  const run = async () => {
    setBusy(true)
    setErr('')
    try {
      setRes(await devApi.sql(sql))
      onChanged?.()
    } catch (e) {
      setErr(e.message)
      setRes(null)
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <textarea
        className="input dev-json"
        style={{ minHeight: 130 }}
        spellCheck={false}
        value={sql}
        onChange={(e) => setSql(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) run()
        }}
      />
      <div className="row" style={{ gap: 6, margin: '8px 0' }}>
        <button className="btn primary" onClick={run} disabled={busy}>
          {busy ? 'در حال اجرا…' : 'اجرا (Ctrl+Enter)'}
        </button>
        <span className="muted" style={{ fontSize: 11.5 }}>
          یک دستور در هر بار. SELECT نتیجه برمی‌گرداند، بقیه تعداد ردیف‌های تغییر یافته.
        </span>
      </div>
      {err && <div className="err">{err}</div>}
      {res && res.kind === 'write' && (
        <div className="pill" style={{ color: 'var(--green)' }}>
          {toFa(res.rowcount)} ردیف تغییر کرد · {toFa(res.ms)} ms
        </div>
      )}
      {res && res.kind === 'select' && (
        <div className="table-wrap" style={{ maxHeight: 420, overflow: 'auto' }}>
          <table className="table dev-table">
            <thead>
              <tr>{res.columns.map((c) => <th key={c}>{c}</th>)}</tr>
            </thead>
            <tbody>
              {res.rows.map((r, i) => (
                <tr key={i}>
                  {r.map((v, j) => (
                    <td key={j} className="mono" title={jsonText(v)}>{String(jsonText(v)).slice(0, 60)}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
          <div className="muted" style={{ fontSize: 11.5, padding: 8 }}>
            {toFa(res.count)} ردیف{res.truncated ? ' (نمایش محدود شد)' : ''} · {toFa(res.ms)} ms
          </div>
        </div>
      )}
    </>
  )
}

function BackupTab({ onChanged }) {
  const [mode, setMode] = useState('merge')
  const [msg, setMsg] = useState('')
  const [err, setErr] = useState('')
  const [file, setFile] = useState(null)

  const restore = async () => {
    if (!file) return
    setErr('')
    setMsg('')
    try {
      const text = await file.text()
      const r = await devApi.restore(JSON.parse(text), mode)
      setMsg(`بازگردانی انجام شد: ${JSON.stringify(r.counts || r)}`)
      onChanged?.()
    } catch (e) {
      setErr(e.message)
    }
  }

  return (
    <>
      <div className="section-title" style={{ fontSize: 13, marginBottom: 8 }}>گرفتن پشتیبان</div>
      <div className="row" style={{ gap: 8, marginBottom: 14 }}>
        <a className="btn" href={devApi.backupUrl(false)}>دانلود (بدون ترددها)</a>
        <a className="btn" href={devApi.backupUrl(true)}>دانلود با ترددها</a>
        <span className="muted" style={{ fontSize: 11.5 }}>
          تنظیمات، دوربین‌ها و لیست سفید/سیاه؛ ترددها اختیاری‌اند چون فایل را بزرگ می‌کنند.
        </span>
      </div>

      <div className="section-title" style={{ fontSize: 13, marginBottom: 8 }}>بازگردانی</div>
      <div className="row" style={{ gap: 8, flexWrap: 'wrap' }}>
        <input
          className="input"
          style={{ flex: '1 1 240px' }}
          type="file"
          accept="application/json"
          onChange={(e) => setFile(e.target.files?.[0] || null)}
        />
        <select className="input" style={{ width: 170 }} value={mode} onChange={(e) => setMode(e.target.value)}>
          <option value="merge">ادغام با داده‌های فعلی</option>
          <option value="replace">جایگزینی کامل</option>
        </select>
        <button className="btn primary" onClick={restore} disabled={!file}>بازگردانی</button>
      </div>
      {err && <div className="err" style={{ marginTop: 10 }}>{err}</div>}
      {msg && <div className="pill" style={{ color: 'var(--green)', marginTop: 10 }}>{msg}</div>}
    </>
  )
}

function InfoTab({ info, onChanged }) {
  const [msg, setMsg] = useState('')
  const [err, setErr] = useState('')

  const vacuum = async () => {
    setErr('')
    setMsg('')
    try {
      const r = await devApi.vacuum()
      setMsg(`VACUUM انجام شد — ${fmtBytes(r.before)} → ${fmtBytes(r.after)} (${fmtBytes(r.saved)} آزاد شد)`)
      onChanged?.()
    } catch (e) {
      setErr(e.message)
    }
  }

  if (!info) return <div className="empty">در حال خواندن اطلاعات…</div>
  return (
    <>
      <div style={{ marginBottom: 12 }}>
        <div className="kv">
          <div className="kv-k">فایل دیتابیس</div>
          <div className="kv-v mono" style={{ direction: 'ltr', textAlign: 'left' }}>{info.db_path}</div>
        </div>
        <div className="kv">
          <div className="kv-k">حجم</div>
          <div className="kv-v">{fmtBytes(info.db_size)}</div>
        </div>
        <div className="kv">
          <div className="kv-k">پوشه تصاویر</div>
          <div className="kv-v mono" style={{ direction: 'ltr', textAlign: 'left' }}>{info.snapshot_dir}</div>
        </div>
        <div className="kv">
          <div className="kv-k">SQLite</div>
          <div className="kv-v">{info.sqlite_version}</div>
        </div>
        <div className="kv">
          <div className="kv-k">صفحه‌ها</div>
          <div className="kv-v">
            {toFa(info.page.count)} صفحه × {toFa(info.page.size)} بایت ({toFa(info.page.free)} آزاد)
          </div>
        </div>
        <div className="kv">
          <div className="kv-k">رمز ساخته‌شده</div>
          <div className="kv-v">
            {info.dev_password_from_env ? (
              <span className="tag green">از ALPR_DEV_PASSWORD</span>
            ) : (
              <span className="tag amber">رمز پیش‌فرض داخل کد</span>
            )}
          </div>
        </div>
      </div>

      <div className="section-title" style={{ fontSize: 13, marginBottom: 8 }}>ردیف‌های هر جدول</div>
      <div className="dev-tables">
        {(info.tables || []).map((t) => (
          <span key={t} className="dev-tab">
            {t}<span className="muted"> {toFa(info.counts?.[t] ?? 0)}</span>
          </span>
        ))}
      </div>

      <div className="row" style={{ gap: 8, marginTop: 14 }}>
        <button className="btn" onClick={vacuum}>فشرده‌سازی دیتابیس (VACUUM)</button>
        <span className="muted" style={{ fontSize: 11.5 }}>
          ردیف‌های حذف‌شده فضای فایل را آزاد نمی‌کنند؛ VACUUM این فضا را برمی‌گرداند.
        </span>
      </div>
      {err && <div className="err" style={{ marginTop: 10 }}>{err}</div>}
      {msg && <div className="pill" style={{ color: 'var(--green)', marginTop: 10 }}>{msg}</div>}
    </>
  )
}

export default function Dev() {
  const [authed, setAuthed] = useState(!!getDevToken())
  const [password, setPassword] = useState('')
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const [tab, setTab] = useState('tables')
  const [tables, setTables] = useState([])
  const [info, setInfo] = useState(null)

  // Refresh the table counts and the info panel. The rows themselves are owned
  // by TablesTab, so this must not remount it (that would lose which table and
  // which page the operator was on).
  const reload = useCallback(() => {
    devApi.tables().then((r) => setTables(r.tables || [])).catch(() => {})

    devApi.info().then(setInfo).catch(() => {})
  }, [])

  useEffect(() => {
    if (!authed) return
    devApi.session().then((r) => {
      if (!r.ok) {
        clearDevToken()
        setAuthed(false)
      } else {
        reload()
      }
    })
  }, [authed, reload])

  const login = async (e) => {
    e?.preventDefault()
    setBusy(true)
    setErr('')
    try {
      const r = await devApi.login(password)
      setDevToken(r.token)
      setPassword('')
      setAuthed(true)
    } catch (e2) {
      setErr(e2.message)
    } finally {
      setBusy(false)
    }
  }

  const leave = () => {
    clearDevToken()
    setAuthed(false)
    setTables([])
    setInfo(null)
  }

  const body = useMemo(() => {
    if (tab === 'tables') {
      return tables.length ? (
        <TablesTab tables={tables} onChanged={reload} />
      ) : (
        <div className="empty">در حال خواندن جداول…</div>
      )
    }
    if (tab === 'sql') return <SqlTab onChanged={reload} />
    if (tab === 'backup') return <BackupTab onChanged={reload} />
    return <InfoTab info={info} onChanged={reload} />
  }, [tab, tables, info, reload])

  if (!authed) {
    return (
      <div className="login-wrap">
        <form className="login-card" onSubmit={login} style={{ maxWidth: 380 }}>
          <div className="login-brand">
            <div className="brand-mark">د</div>
            <div>
              <div className="login-title">حالت توسعه</div>
              <div className="login-sub">دسترسی مستقیم به دیتابیس — فقط برای مدیر سامانه</div>
            </div>
          </div>
          <div className="field" style={{ marginTop: 16 }}>
            <label>رمز بخش توسعه</label>
            <input
              className="input"
              type="password"
              autoFocus
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              style={{ direction: 'ltr', textAlign: 'left' }}
            />
          </div>
          {err && <div className="err">{err}</div>}
          <button className="btn primary" style={{ width: '100%', marginTop: 12 }} disabled={busy || !password}>
            {busy ? 'در حال بررسی…' : 'ورود به بخش توسعه'}
          </button>
          <div className="hint" style={{ marginTop: 12 }}>
            این صفحه رمز کاربری سامانه را قبول نمی‌کند و نشست آن به‌طور کامل جدا از ورود عادی است.
          </div>
        </form>
      </div>
    )
  }

  return (
    <div className="shell" style={{ display: 'block' }}>
      <div className="main" style={{ maxWidth: 1280, margin: '0 auto', paddingTop: 18 }}>
        <div className="spread" style={{ marginBottom: 12 }}>
          <div>
            <h1 className="page-title">حالت توسعه /dev</h1>
            <div className="page-sub">دسترسی مستقیم به SQLite: مشاهده، ویرایش، حذف، SQL و پشتیبان‌گیری</div>
          </div>
          <div className="row" style={{ gap: 8 }}>
            <a className="btn sm" href="/">بازگشت به سامانه</a>
            <button className="btn sm" onClick={leave}>خروج</button>
          </div>
        </div>

        <div className="err" style={{ marginBottom: 12 }}>
          این بخش هیچ محدودیتی ندارد: هر ردیفی را می‌توانید تغییر دهد یا پاک کند. قبل از تغییر، پشتیبان بگیرید.
        </div>

        <div className="dev-tabs">
          {TABS.map((t) => (
            <button
              key={t.id}
              className={'dev-tab' + (tab === t.id ? ' on' : '')}
              onClick={() => setTab(t.id)}
            >
              <span style={{ marginInlineEnd: 6 }}>{t.icon}</span>
              {t.label}
            </button>
          ))}
        </div>

        <div className="card">{body}</div>
      </div>
    </div>
  )
}
