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
  snapshotUrl: (name) => '/api/snapshots/' + encodeURIComponent(name),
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
