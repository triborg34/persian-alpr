const API_KEY = import.meta.env.VITE_API_KEY || ''
const H = API_KEY ? { 'X-API-Key': API_KEY } : {}

async function req(path, opts = {}) {
  const res = await fetch('/api' + path, {
    ...opts,
    headers: { ...H, ...(opts.body && !(opts.body instanceof FormData) ? { 'Content-Type': 'application/json' } : {}), ...(opts.headers || {}) },
  })
  if (!res.ok) {
    let msg = res.statusText
    try { msg = (await res.json()).detail || msg } catch { /* keep */ }
    throw new Error(msg)
  }
  return res.headers.get('content-type')?.includes('json') ? res.json() : res
}

export const api = {
  health: () => req('/health'),
  stats: () => req('/stats'),
  cameras: () => req('/cameras'),
  addCamera: (body) => req('/cameras', { method: 'POST', body: JSON.stringify(body) }),
  updateCamera: (id, body) => req(`/cameras/${id}`, { method: 'PUT', body: JSON.stringify(body) }),
  deleteCamera: (id) => req(`/cameras/${id}`, { method: 'DELETE' }),
  startCamera: (id) => req(`/cameras/${id}/start`, { method: 'POST' }),
  stopCamera: (id) => req(`/cameras/${id}/stop`, { method: 'POST' }),
  detections: (q = '') => req('/detections' + q),
  plateData: () => req('/plate_data'),
  watchlist: () => req('/watchlist'),
  addWatch: (body) => req('/watchlist', { method: 'POST', body: JSON.stringify(body) }),
  deleteWatch: (id) => req(`/watchlist/${id}`, { method: 'DELETE' }),
  recognize: async (file, save = false) => {
    const fd = new FormData()
    fd.append('file', file)
    return req(`/recognize?save=${save}`, { method: 'POST', body: fd })
  },
  recognizeAnnotated: async (file) => {
    const fd = new FormData()
    fd.append('file', file)
    const res = await fetch('/api/recognize/annotated', { method: 'POST', body: fd, headers: H })
    if (!res.ok) throw new Error('failed')
    return res.blob()
  },
  exportUrl: (q = '') => '/api/detections/export.csv' + q,
  pdfUrl: (q = '') => '/api/detections/pdf' + q,
  backupUrl: (withDetections = false) => '/api/backup' + (withDetections ? '?with_detections=1' : ''),
  restoreBackup: async (payload, mode = 'merge') => {
    const res = await fetch(`/api/backup/restore?mode=${mode}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...H },
      body: JSON.stringify(payload),
    })
    const body = await res.json().catch(() => ({}))
    if (!res.ok) throw new Error(body.detail || 'بازگردانی انجام نشد')
    return body
  },
  snapshotUrl: (name) => '/api/snapshots/' + encodeURIComponent(name),
  detail: (id) => req(`/detections/${id}`),
  system: () => req('/system'),
  frames: (limit = 24, cameraId) =>
    req(`/frames?limit=${limit}` + (cameraId ? `&camera_id=${cameraId}` : '')),
  models: () => req('/models'),
  settings: () => req('/settings'),
  saveSettings: (body) => req('/settings', { method: 'PUT', body: JSON.stringify(body) }),
  resetSettings: () => req('/settings/reset', { method: 'POST' }),
  previewUrl: (id) => `/api/preview/${id}?t=${Date.now()}`,
}

export function wsUrl() {
  const proto = location.protocol === 'https:' ? 'wss' : 'ws'
  return `${proto}://${location.host}/api/ws`
}

export const PROVINCES = [
  'تهران', 'البرز', 'اصفهان', 'خراسان رضوی', 'خراسان شمالی', 'خراسان جنوبی', 'فارس',
  'آذربایجان شرقی', 'آذربایجان غربی', 'خوزستان', 'مازندران', 'گیلان', 'گلستان', 'کرمان',
  'سیستان و بلوچستان', 'هرمزگان', 'بوشهر', 'کرمانشاه', 'همدان', 'مرکزی', 'قزوین', 'زنجان',
  'سمنان', 'یزد', 'قم', 'لرستان', 'کردستان', 'چهارمحال و بختیاری', 'کهگیلویه و بویراحمد',
  'اردبیل', 'ایلام',
]

/** Compact Iranian plate string, e.g. 14ق34214 (digits in Persian form). */
/** Plate split into its four printed blocks, for styled rendering. */
export const plateParts = (d) => {
  if (!d) return { p1: '', letter: '', p2: '', region: '' }
  // free-zone plates: 5-digit serial + zone code, no middle letter
  if (d.plate_type === 'freezone') {
    const rawZone = String(d.plate || d.plate_compact || '')
    const zone = toFa(rawZone.slice(-2))
    const serial = toFa(d.serial || rawZone.slice(0, -2))
    return { p1: serial, letter: '', p2: '', region: zone, freezone: true, zoneName: d.zone_name || d.province }
  }
  if (d.part1 !== undefined || d.letter !== undefined) {
    return {
      p1: toFa(d.part1 || ''),
      letter: d.letter || '',
      p2: toFa(d.part2 || ''),
      region: toFa(d.region || ''),
    }
  }
  const raw = String(d.plate || d.plate_compact || '')
  const latin = raw.replace(/[۰-۹]/g, (c) => '۰۱۲۳۴۵۶۷۸۹'.indexOf(c))
  const m = latin.match(/^(\d*)([^\d]*)(\d*)(\d{2})$/)
  if (!m) return { p1: '', letter: raw, p2: '', region: '' }
  return { p1: toFa(m[1]), letter: m[2], p2: toFa(m[3]), region: toFa(m[4]) }
}

export const compactPlate = (d) => {
  if (!d) return '—'
  const parts = d.part1 !== undefined ? [d.part1, d.letter, d.part2, d.region] : null
  const raw = parts && parts.some((x) => x)
    ? parts.map((x) => x || '').join('')
    : String(d.plate || d.plate_compact || '')
  return toFa(raw)
}

export const toFa = (n) =>
  String(n ?? '').replace(/[0-9]/g, (d) => '۰۱۲۳۴۵۶۷۸۹'[d])

export const fmtTime = (iso) => {
  if (!iso) return '—'
  const d = new Date(iso)
  return toFa(d.toLocaleTimeString('fa-IR', { hour: '2-digit', minute: '2-digit', second: '2-digit' }))
}

export const fmtDate = (iso) => {
  if (!iso) return '—'
  try {
    return new Date(iso).toLocaleDateString('fa-IR')
  } catch {
    return iso.slice(0, 10)
  }
}
