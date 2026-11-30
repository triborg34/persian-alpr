import { useState } from 'react'
import { toFa } from '../api'

/**
 * Clock-face time picker: click an hour, then click minutes on the ring.
 *
 * Hours 00-11 sit on the outer ring and 12-23 on the inner one, so a full day is
 * reachable without an AM/PM switch. Minutes come in 5-minute steps on the ring
 * plus ±1 minute buttons for the exact value.
 */
export default function ClockTimePicker({ label, value, onChange, placeholder = 'انتخاب ساعت' }) {
  const [open, setOpen] = useState(false)
  const [phase, setPhase] = useState('hour') // hour | minute
  const [hh, mm] = (value || '').split(':')
  const hour = hh === undefined || hh === '' ? null : Number(hh)
  const minute = mm === undefined || mm === '' ? 0 : Number(mm)

  const setHour = (h) => {
    onChange(`${String(h).padStart(2, '0')}:${String(minute).padStart(2, '0')}`)
    setPhase('minute')
  }
  const setMinute = (m) => {
    const h = hour === null ? 0 : hour
    onChange(`${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}`)
  }
  const bump = (d) => {
    let m = (minute + d + 60) % 60
    setMinute(m)
  }

  const R = 92
  const C = 100
  const pos = (i, count, radius) => {
    const a = (i / count) * 2 * Math.PI - Math.PI / 2
    return [C + radius * Math.cos(a), C + radius * Math.sin(a)]
  }

  return (
    <div className="field" style={{ position: 'relative' }}>
      {label && <label>{label}</label>}
      <div className="row" style={{ gap: 6 }}>
        <button type="button" className="input" style={{ textAlign: 'right', cursor: 'pointer' }}
                onClick={() => { setOpen((v) => !v); setPhase('hour') }}>
          {value ? <span className="mono">{toFa(value)}</span> : <span className="muted">{placeholder}</span>}
          <span style={{ float: 'left', opacity: 0.6 }}>🕐</span>
        </button>
        {value && <button type="button" className="btn sm" onClick={() => onChange('')}>✕</button>}
      </div>

      {open && (
        <div className="card" style={{ position: 'absolute', zIndex: 60, top: '100%', marginTop: 6, padding: 10, width: 232 }}>
          <div className="spread" style={{ marginBottom: 6 }}>
            <div className="mono" style={{ fontSize: 18 }}>
              {toFa(String(hour === null ? 0 : hour).padStart(2, '0'))}:{toFa(String(minute).padStart(2, '0'))}
            </div>
            <div className="row" style={{ gap: 4 }}>
              <button type="button" className={'btn sm' + (phase === 'hour' ? ' primary' : '')} onClick={() => setPhase('hour')}>ساعت</button>
              <button type="button" className={'btn sm' + (phase === 'minute' ? ' primary' : '')} onClick={() => setPhase('minute')}>دقیقه</button>
            </div>
          </div>

          <svg viewBox="0 0 200 200" style={{ width: '100%', height: 'auto', display: 'block' }}>
            <circle cx={C} cy={C} r={R + 6} fill="rgba(255,255,255,0.03)" stroke="var(--line)" />
            <circle cx={C} cy={C} r="3" fill="var(--teal)" />

            {phase === 'hour' && (
              <>
                {Array.from({ length: 12 }, (_, i) => i).map((h) => {
                  const [x, y] = pos(h, 12, R)
                  const active = hour === h
                  return (
                    <g key={`o${h}`} onClick={() => setHour(h)} style={{ cursor: 'pointer' }}>
                      <circle cx={x} cy={y} r="13" fill={active ? 'var(--teal)' : 'transparent'} />
                      <text x={x} y={y + 5} textAnchor="middle" fontSize="13"
                            fill={active ? '#04222a' : 'var(--muted)'}>{toFa(h)}</text>
                    </g>
                  )
                })}
                {Array.from({ length: 12 }, (_, i) => i + 12).map((h) => {
                  const [x, y] = pos(h - 12, 12, R - 42)
                  const active = hour === h
                  return (
                    <g key={`i${h}`} onClick={() => setHour(h)} style={{ cursor: 'pointer' }}>
                      <circle cx={x} cy={y} r="11" fill={active ? 'var(--teal)' : 'transparent'} />
                      <text x={x} y={y + 4} textAnchor="middle" fontSize="11"
                            fill={active ? '#04222a' : 'var(--muted)'}>{toFa(h)}</text>
                    </g>
                  )
                })}
              </>
            )}

            {phase === 'minute' && (
              <>
                {Array.from({ length: 12 }, (_, i) => i * 5).map((m, i) => {
                  const [x, y] = pos(i, 12, R)
                  const active = minute === m
                  return (
                    <g key={m} onClick={() => setMinute(m)} style={{ cursor: 'pointer' }}>
                      <circle cx={x} cy={y} r="14" fill={active ? 'var(--teal)' : 'transparent'} />
                      <text x={x} y={y + 5} textAnchor="middle" fontSize="13"
                            fill={active ? '#04222a' : 'var(--muted)'}>{toFa(String(m).padStart(2, '0'))}</text>
                    </g>
                  )
                })}
                <line x1={C} y1={C} {...(() => {
                  const [x, y] = pos(minute / 5, 12, R - 10)
                  return { x2: x, y2: y }
                })()} stroke="var(--teal)" strokeWidth="2" />
              </>
            )}
          </svg>

          <div className="row" style={{ gap: 6, marginTop: 6, justifyContent: 'center' }}>
            <button type="button" className="btn sm" onClick={() => bump(-1)}>−۱ د</button>
            <button type="button" className="btn sm" onClick={() => bump(1)}>+۱ د</button>
            <button type="button" className="btn sm" onClick={() => { onChange(''); setOpen(false) }}>پاک</button>
            <button type="button" className="btn sm" onClick={() => setOpen(false)}>تأیید</button>
          </div>
        </div>
      )}
    </div>
  )
}
