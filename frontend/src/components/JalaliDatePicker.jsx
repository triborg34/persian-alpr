import { useEffect, useMemo, useRef, useState } from 'react'
import {
  MONTHS_FA, WEEKDAYS_FA, formatJalali, isoToJalali, jalaliToISO, monthLength, todayJalali, weekdayIndex,
} from '../lib/jalali'
import { toFa } from '../api'

/**
 * Jalali date picker with a month grid.
 *
 * The value exchanged with the parent is an ISO date ("2026-01-31") because that
 * is what the API compares against `ts`, while everything shown is Jalali.
 */
export default function JalaliDatePicker({ label, value, onChange, placeholder = 'انتخاب تاریخ' }) {
  const [open, setOpen] = useState(false)
  const current = isoToJalali(value) || todayJalali()
  const [view, setView] = useState(current)
  const boxRef = useRef(null)

  useEffect(() => { setView(isoToJalali(value) || todayJalali()) }, [value])

  useEffect(() => {
    if (!open) return
    const onDoc = (e) => { if (boxRef.current && !boxRef.current.contains(e.target)) setOpen(false) }
    document.addEventListener('mousedown', onDoc)
    return () => document.removeEventListener('mousedown', onDoc)
  }, [open])

  const days = useMemo(() => {
    const len = monthLength(view.jy, view.jm)
    const first = weekdayIndex(view.jy, view.jm, 1)
    const cells = Array.from({ length: first }, () => null)
    for (let d = 1; d <= len; d += 1) cells.push(d)
    return cells
  }, [view.jy, view.jm])

  const shift = (months) => {
    let jm = view.jm + months
    let jy = view.jy
    while (jm > 12) { jm -= 12; jy += 1 }
    while (jm < 1) { jm += 12; jy -= 1 }
    setView({ jy, jm, jd: 1 })
  }

  const pick = (d) => {
    onChange(jalaliToISO({ jy: view.jy, jm: view.jm, jd: d }))
    setOpen(false)
  }

  const today = todayJalali()
  const shown = isoToJalali(value)

  return (
    <div className="field" ref={boxRef} style={{ position: 'relative' }}>
      {label && <label>{label}</label>}
      <div className="row" style={{ gap: 6 }}>
        <button type="button" className="input" style={{ textAlign: 'right', cursor: 'pointer' }}
                onClick={() => setOpen((v) => !v)}>
          {shown ? toFa(formatJalali(shown)) : <span className="muted">{placeholder}</span>}
          <span style={{ float: 'left', opacity: 0.6 }}>▾</span>
        </button>
        {value && (
          <button type="button" className="btn sm" title="پاک کردن" onClick={() => onChange('')}>✕</button>
        )}
      </div>

      {open && (
        <div className="card" style={{ position: 'absolute', zIndex: 60, top: '100%', marginTop: 6, padding: 10, width: 268 }}>
          <div className="spread" style={{ marginBottom: 8 }}>
            <button type="button" className="btn sm" onClick={() => shift(-1)}>‹</button>
            <div className="row" style={{ gap: 6 }}>
              <select className="input" style={{ padding: '2px 6px' }} value={view.jm}
                      onChange={(e) => setView({ ...view, jm: Number(e.target.value) })}>
                {MONTHS_FA.map((m, i) => <option key={m} value={i + 1}>{m}</option>)}
              </select>
              <input className="input mono" style={{ width: 66, padding: '2px 6px' }} type="number"
                     value={view.jy} onChange={(e) => setView({ ...view, jy: Number(e.target.value) || view.jy })} />
            </div>
            <button type="button" className="btn sm" onClick={() => shift(1)}>›</button>
          </div>

          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(7, 1fr)', gap: 2, fontSize: 11 }}
               className="muted">
            {WEEKDAYS_FA.map((w) => <div key={w} style={{ textAlign: 'center' }}>{w}</div>)}
          </div>
          <div style={{ display: 'grid', gridTemplateColumns: 'repeat(7, 1fr)', gap: 2, marginTop: 4 }}>
            {days.map((d, i) => (
              <div key={i}>
                {d && (
                  <button
                    type="button"
                    className="btn sm"
                    onClick={() => pick(d)}
                    style={{
                      width: '100%', padding: '4px 0',
                      background: shown && shown.jy === view.jy && shown.jm === view.jm && shown.jd === d
                        ? 'var(--teal)' : undefined,
                      color: shown && shown.jy === view.jy && shown.jm === view.jm && shown.jd === d
                        ? '#04222a' : undefined,
                      outline: today.jy === view.jy && today.jm === view.jm && d === today.jd
                        ? '1px dashed var(--teal)' : 'none',
                    }}
                  >
                    {toFa(d)}
                  </button>
                )}
              </div>
            ))}
          </div>

          <div className="row" style={{ gap: 6, marginTop: 8, justifyContent: 'flex-end' }}>
            <button type="button" className="btn sm" onClick={() => { setView(today); onChange(jalaliToISO(today)); setOpen(false) }}>
              امروز
            </button>
            <button type="button" className="btn sm" onClick={() => { onChange(''); setOpen(false) }}>پاک کردن</button>
          </div>
        </div>
      )}
    </div>
  )
}
