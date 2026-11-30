import { useEffect, useRef } from 'react'
import { toFa } from '../api'

/**
 * Plate search built the way a plate is written: two digits, a letter, then the
 * rest. Nobody has to remember whether the middle character was ی or ي, and the
 * letter list comes from the same table the decoder uses, so it can never offer
 * a character an Iranian plate cannot contain.
 *
 * Emits the compact search string the API expects ("67ی23414"); a partial entry
 * still searches (e.g. only the two digits).
 */
export default function PlateSearchInput({ value, onChange, letters = [] }) {
  const parts = splitParts(value)
  const refs = { p1: useRef(null), p2: useRef(null) }

  // drop an invalid letter if the list changed underneath us
  useEffect(() => {
    if (parts.letter && letters.length && !letters.includes(parts.letter)) {
      onChange(joinParts({ ...parts, letter: '' }))
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [letters])

  const set = (field, raw) => {
    const next = { ...parts, [field]: raw }
    if (field === 'p1' && digitsOf(raw).length === 2) refs.p2.current?.focus()
    onChange(joinParts(next))
  }

  return (
    <div className="row" style={{ gap: 4, alignItems: 'center', direction: 'ltr' }}>
      <input
        className="input mono"
        style={{ width: 46, textAlign: 'center' }}
        inputMode="numeric"
        maxLength={2}
        placeholder="۶۷"
        title="دو رقم اول"
        value={toFa(parts.p1)}
        onChange={(e) => set('p1', digitsOf(e.target.value).slice(0, 2))}
        ref={refs.p1}
      />
      <select
        className="input"
        style={{ width: 76, textAlign: 'center' }}
        value={parts.letter}
        title="حرف پلاک"
        onChange={(e) => {
          set('letter', e.target.value)
          refs.p2.current?.focus()
        }}
      >
        <option value="">— حرف —</option>
        {letters.map((l) => <option key={l} value={l}>{l}</option>)}
      </select>
      <input
        className="input mono"
        style={{ width: 104, textAlign: 'center' }}
        inputMode="numeric"
        maxLength={5}
        placeholder="۲۳۴۱۴"
        title="سه رقم و کد استان"
        value={toFa(parts.p2)}
        onChange={(e) => set('p2', digitsOf(e.target.value).slice(0, 5))}
        ref={refs.p2}
      />
    </div>
  )
}

function digitsOf(text) {
  return String(text || '')
    .replace(/[۰-۹]/g, (c) => String('۰۱۲۳۴۵۶۷۸۹'.indexOf(c)))
    .replace(/[٠-٩]/g, (c) => String('٠١٢٣٤٥٦٧٨٩'.indexOf(c)))
    .replace(/[^0-9]/g, '')
}

/** "67ی23414" -> {p1: '67', letter: 'ی', p2: '23414'} */
export function splitParts(value) {
  const text = String(value || '')
  const m = text.match(/^(\d{0,2})([^0-9]*)(\d{0,5})$/)
  if (!m) return { p1: digitsOf(text).slice(0, 2), letter: '', p2: digitsOf(text).slice(2, 7) }
  return { p1: m[1] || '', letter: m[2] || '', p2: m[3] || '' }
}

export function joinParts({ p1, letter, p2 }) {
  return `${p1 || ''}${letter || ''}${p2 || ''}`
}
