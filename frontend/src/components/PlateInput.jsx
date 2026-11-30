import { useEffect, useId, useMemo, useRef, useState } from 'react'
import { toFa } from '../api'

/**
 * Iranian plate input, shaped like the metal plate: 2 digits | letter | 3 digits | region,
 * with an RTL letter picker that names each letter's vehicle class.
 *
 * Behaviour ported from the shadcn/Tailwind original into this app's plain
 * React + CSS stack:
 *  - digits flow through the boxes (full box -> next box, backspace -> previous);
 *    typing into a full box starts it over;
 *  - Persian/Latin digits, Arabic ي/ك and «ا» for «الف» are all accepted, and
 *    pasting a whole plate into the first box fills every segment;
 *  - the picker is a 7-column RTL grid with keyboard navigation (arrows, Home/End,
 *    Enter, Escape) and type-ahead;
 *  - the value exchanged with the parent stays the compact string the API uses
 *    ("84د95343"), so callers did not have to change.
 */

const LEN = { left: 2, middle: 3, region: 2 }
const COLS = 7
const DIGITS_FA = '۰۱۲۳۴۵۶۷۸۹'

function toLatin(text) {
  return String(text || '')
    .replace(/[۰-۹]/g, (c) => String(DIGITS_FA.indexOf(c)))
    .replace(/[٠-٩]/g, (c) => String('٠١٢٣٤٥٦٧٨٩'.indexOf(c)))
}

const ONE_TO_ONE = { 'ي': 'ی', 'ى': 'ی', 'ئ': 'ی', 'ك': 'ک', 'ھ': 'ه', 'ہ': 'ه', 'ة': 'ه' }

function normaliseLetter(raw) {
  const s = String(raw || '').replace(/[\u200c\u200d]/g, '').trim()
  if (!s) return ''
  const words = { 'الف': 'الف', 'ألف': 'الف', 'آلف': 'الف', 'ا': 'الف', 'أ': 'الف', 'آ': 'الف' }
  if (words[s]) return words[s]
  if (s.length === 1) return ONE_TO_ONE[s] || s
  return [...s].map((c) => ONE_TO_ONE[c] || c).join('')
}

export function parsePlateInput(text) {
  const s = toLatin(text).replace(/[^\d\u0600-\u06FF]/g, '')
  const m = s.match(/^(\d{0,2})([^\d]*)(\d*)$/)
  if (!m) return { left: '', letter: '', middle: '', region: '' }
  const digits = m[3]
  return {
    left: m[1],
    letter: normaliseLetter(m[2]),
    middle: digits.slice(0, LEN.middle),
    region: digits.slice(LEN.middle, LEN.middle + LEN.region),
  }
}

export function stringifyPlate(v) {
  return `${v.left || ''}${v.letter || ''}${v.middle || ''}${v.region || ''}`
}

function typedInto(oldS, nextS, max) {
  if (nextS.length <= max || oldS.length < max) return nextS.slice(0, max)
  let i = 0
  while (i < oldS.length && oldS[i] === nextS[i]) i += 1
  return nextS.slice(i, i + nextS.length - oldS.length).slice(0, max)
}

export default function PlateInput({ value, onChange, letters = [], size = 'md', disabled, id }) {
  const v = useMemo(() => parsePlateInput(value), [value])
  const options = useMemo(() => {
    if (!letters || letters.length === 0) return []
    return letters.map((l) => (typeof l === 'string' ? { letter: l, label: '' } : l))
  }, [letters])
  const allowed = useMemo(() => new Set(options.map((o) => o.letter)), [options])

  const [open, setOpen] = useState(false)
  const [active, setActive] = useState(0)
  const [hovered, setHovered] = useState(null)
  const root = useRef(null)
  const refs = useRef({ left: null, letter: null, middle: null, region: null })
  const optionRefs = useRef([])
  const listId = useId()

  const commit = (next) => onChange?.(stringifyPlate(next))
  const focus = (k) => refs.current[k]?.focus()

  useEffect(() => {
    if (!open) return
    const onDoc = (e) => { if (root.current && !root.current.contains(e.target)) setOpen(false) }
    document.addEventListener('mousedown', onDoc)
    return () => document.removeEventListener('mousedown', onDoc)
  }, [open])

  useEffect(() => {
    if (open) optionRefs.current[active]?.focus()
  }, [open, active])

  const chooseLetter = (letter) => {
    commit({ ...v, letter })
    setOpen(false)
    focus('middle')
  }

  const openList = () => {
    setActive(Math.max(0, options.findIndex((o) => o.letter === v.letter)))
    setHovered(null)
    setOpen(true)
  }

  const onDigits = (key, raw, nextKey) => {
    const text = toLatin(raw)
    // a whole plate pasted into the first box fills every segment
    if (key === 'left' && /[^\d]/.test(text)) {
      const p = parsePlateInput(text)
      if (p.letter || p.middle) {
        commit(p)
        focus(p.region ? 'region' : p.middle.length === LEN.middle ? 'region' : 'letter')
        return
      }
    }
    const d = typedInto(v[key], text.replace(/\D/g, ''), LEN[key])
    commit({ ...v, [key]: d })
    if (d.length === LEN[key] && nextKey) focus(nextKey)
  }

  const onDigitsKey = (e, key, prevKey) => {
    if (e.key === 'Backspace' && !v[key] && prevKey) {
      e.preventDefault()
      focus(prevKey)
    }
  }

  const onLetterKey = (e) => {
    if (e.key === 'Backspace') {
      e.preventDefault()
      if (v.letter) commit({ ...v, letter: '' })
      else focus('left')
      return
    }
    if (e.key === 'Enter' || e.key === ' ' || e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault()
      openList()
      return
    }
    if (e.key.length === 1) {
      const letter = normaliseLetter(e.key)
      if (letter && allowed.has(letter)) {
        e.preventDefault()
        chooseLetter(letter)
      }
    }
  }

  const onListKey = (e) => {
    const n = options.length
    if (!n) return
    const move = (i) => {
      e.preventDefault()
      setActive(((i % n) + n) % n)
    }
    switch (e.key) {
      // the picker is RTL: «left» is the next letter, «right» the previous one
      case 'ArrowLeft': return move(active + 1)
      case 'ArrowRight': return move(active - 1)
      case 'ArrowDown': return move(active + COLS)
      case 'ArrowUp': return move(active - COLS)
      case 'Home': return move(0)
      case 'End': return move(n - 1)
      case 'Enter':
      case ' ':
        e.preventDefault()
        return chooseLetter(options[active].letter)
      case 'Escape':
        e.preventDefault()
        setOpen(false)
        return focus('letter')
      case 'Tab':
        return setOpen(false)
      default: {
        const letter = e.key.length === 1 ? normaliseLetter(e.key) : null
        if (letter && allowed.has(letter)) {
          e.preventDefault()
          chooseLetter(letter)
        }
      }
    }
  }

  const described = hovered || options[active]?.letter || v.letter
  const describedLabel = options.find((o) => o.letter === described)?.label
  const cls = `pi pi-${size}`

  return (
    <div className="pi-wrap" ref={root}>
      <div className={cls} role="group" aria-label="پلاک خودرو" dir="ltr">
        <span className="pi-ir" aria-hidden>
          <b>I.R.</b>
          <b>IRAN</b>
        </span>

        <input
          id={id}
          ref={(el) => { refs.current.left = el }}
          aria-label="دو رقم اول"
          inputMode="numeric"
          autoComplete="off"
          disabled={disabled}
          value={toFa(v.left)}
          placeholder="۱۲"
          onChange={(e) => onDigits('left', e.target.value, 'letter')}
          onKeyDown={(e) => onDigitsKey(e, 'left', null)}
          onFocus={(e) => e.target.select()}
          className="pi-box pi-left"
        />

        <button
          ref={(el) => { refs.current.letter = el }}
          type="button"
          aria-label={v.letter ? `حرف پلاک: ${v.letter}` : 'حرف پلاک'}
          aria-haspopup="listbox"
          aria-expanded={open}
          aria-controls={open ? listId : undefined}
          disabled={disabled}
          onClick={() => (open ? setOpen(false) : openList())}
          onKeyDown={onLetterKey}
          className={`pi-letter${v.letter ? '' : ' empty'}${open ? ' open' : ''}`}
        >
          {v.letter || 'ب'}
        </button>

        <input
          ref={(el) => { refs.current.middle = el }}
          aria-label="سه رقم"
          inputMode="numeric"
          autoComplete="off"
          disabled={disabled}
          value={toFa(v.middle)}
          placeholder="۳۴۵"
          onChange={(e) => onDigits('middle', e.target.value, 'region')}
          onKeyDown={(e) => onDigitsKey(e, 'middle', 'letter')}
          onFocus={(e) => e.target.select()}
          className="pi-box pi-middle"
        />

        <span className="pi-region">
          <span className="pi-region-lbl" aria-hidden>ایران</span>
          <input
            ref={(el) => { refs.current.region = el }}
            aria-label="کد شهر"
            inputMode="numeric"
            autoComplete="off"
            disabled={disabled}
            value={toFa(v.region)}
            placeholder="۱۱"
            onChange={(e) => onDigits('region', e.target.value, null)}
            onKeyDown={(e) => onDigitsKey(e, 'region', 'middle')}
            onFocus={(e) => e.target.select()}
            className="pi-box pi-code"
          />
        </span>
      </div>

      {open && (
        <div
          className="pi-list"
          id={listId}
          role="listbox"
          aria-label="حرف پلاک"
          dir="rtl"
          tabIndex={-1}
          onKeyDown={onListKey}
          onMouseLeave={() => setHovered(null)}
        >
          <div className="pi-grid">
            {options.map((o, i) => {
              const selected = o.letter === v.letter
              return (
                <button
                  key={o.letter}
                  ref={(el) => { optionRefs.current[i] = el }}
                  type="button"
                  role="option"
                  aria-selected={selected}
                  aria-label={`${o.letter}، ${o.label}`}
                  tabIndex={i === active ? 0 : -1}
                  onClick={() => chooseLetter(o.letter)}
                  onMouseEnter={() => setHovered(o.letter)}
                  onFocus={() => setActive(i)}
                  className={`pi-opt${selected ? ' sel' : ''}${o.label && o.label !== 'خودروهای شخصی' ? ' other' : ''}`}
                >
                  {o.letter}
                </button>
              )
            })}
          </div>
          <p className="pi-desc" aria-hidden>
            {described && describedLabel
              ? <>{described}<span className="pi-dot">·</span>{describedLabel}</>
              : 'حرف پلاک را انتخاب کنید'}
          </p>
        </div>
      )}
    </div>
  )
}
