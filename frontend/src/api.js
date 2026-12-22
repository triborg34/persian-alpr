const API_KEY = import.meta.env.VITE_API_KEY || ''
const SESSION_KEY = 'alpr.session'

/** The bearer token the login page stored; '' when nobody is signed in. */
export const getToken = () => localStorage.getItem(SESSION_KEY) || ''
export const setToken = (t) => (t ? localStorage.setItem(SESSION_KEY, t) : localStorage.removeItem(SESSION_KEY))
export const clearToken = () => localStorage.removeItem(SESSION_KEY)

/** 'auth:expired' is dispatched when the server rejects the session (HTTP 401). */
const expired = () => {
  clearToken()
  window.dispatchEvent(new Event('auth:expired'))
}

function headers(extra = {}) {
  const token = getToken()
  return {
    ...(API_KEY ? { 'X-API-Key': API_KEY } : {}),
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
    ...extra,
  }
}

/** A URL the browser opens itself (image, CSV, PDF, backup): the session rides in
 *  the query string because a plain <img>/<a> cannot send an Authorization header. */
const withSession = (url) => {
  const t = getToken()
  if (!t || !url || url.includes('auth=')) return url
  return url + (url.includes('?') ? '&' : '?') + 'auth=' + encodeURIComponent(t)
}

/** Some endpoints hand back ready-made /api/snapshots/... URLs (crop_url,
 *  frame_url). Those bypass the helpers above and came back as
 *  {"detail":"برای دسترسی باید وارد شوید"} inside an <img>, so every such string
 *  in a JSON answer gets the session added on the way in. */
function secure(value) {
  if (typeof value === 'string') return value.startsWith('/api/') ? withSession(value) : value
  if (Array.isArray(value)) return value.map(secure)
  if (value && typeof value === 'object') {
    const out = {}
    for (const [k, v] of Object.entries(value)) out[k] = secure(v)
    return out
  }
  return value
}

async function req(path, opts = {}) {
  const res = await fetch('/api' + path, {
    ...opts,
    headers: headers({
      ...(opts.body && !(opts.body instanceof FormData) ? { 'Content-Type': 'application/json' } : {}),
      ...(opts.headers || {}),
    }),
  })
  if (res.status === 401) {
    expired()
    let msg = 'برای دسترسی باید وارد شوید'
    try { msg = (await res.json()).detail || msg } catch { /* keep */ }
    throw new Error(msg)
  }
  if (!res.ok) {
    let msg = res.statusText
    try { msg = (await res.json()).detail || msg } catch { /* keep */ }
    throw new Error(msg)
  }
  return res.headers.get('content-type')?.includes('json') ? res.json().then(secure) : res
}

export const api = {
  health: () => req('/health'),
  authStatus: () => req('/auth/status'),
  login: (username, password, remember = false) =>
    req('/auth/login', { method: 'POST', body: JSON.stringify({ username, password, remember }) }),
  setupAdmin: (username, password, display_name, remember = false) =>
    req('/auth/setup', { method: 'POST', body: JSON.stringify({ username, password, display_name, remember }) }),
  me: () => req('/auth/me'),
  logout: () => req('/auth/logout', { method: 'POST' }),
  changePassword: (current, password) =>
    req('/auth/password', { method: 'POST', body: JSON.stringify({ current, password }) }),
  users: () => req('/users'),
  addUser: (body) => req('/users', { method: 'POST', body: JSON.stringify(body) }),
  updateUser: (id, body) => req(`/users/${id}`, { method: 'PATCH', body: JSON.stringify(body) }),
  deleteUser: (id) => req(`/users/${id}`, { method: 'DELETE' }),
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
  updateWatch: (id, body) =>
    req(`/watchlist/${id}`, { method: 'PUT', body: JSON.stringify(body) }),
  deleteWatch: (id) => req(`/watchlist/${id}`, { method: 'DELETE' }),
  recognize: async (file, save = false) => {
    const fd = new FormData()
    fd.append('file', file)
    return req(`/recognize?save=${save}`, { method: 'POST', body: fd })
  },
  recognizeAnnotated: async (file) => {
    const fd = new FormData()
    fd.append('file', file)
    const res = await fetch('/api/recognize/annotated', { method: 'POST', body: fd, headers: headers() })
    if (!res.ok) throw new Error('failed')
    return res.blob()
  },
  exportUrl: (q = '') => withSession('/api/detections/export.csv' + q),
  pdfUrl: (q = '') => withSession('/api/detections/pdf' + q),
  backupUrl: (withDetections = false) =>
    withSession('/api/backup' + (withDetections ? '?with_detections=1' : '')),
  restoreBackup: async (payload, mode = 'merge') => {
    const res = await fetch(`/api/backup/restore?mode=${mode}`, {
      method: 'POST',
      headers: headers({ 'Content-Type': 'application/json' }),
      body: JSON.stringify(payload),
    })
    const body = await res.json().catch(() => ({}))
    if (!res.ok) throw new Error(body.detail || 'بازگردانی انجام نشد')
    return body
  },
  snapshotUrl: (name) => withSession('/api/snapshots/' + encodeURIComponent(name)),
  detail: (id) => req(`/detections/${id}`),
  system: () => req('/system'),
  frames: (limit = 24, cameraId) =>
    req(`/frames?limit=${limit}` + (cameraId ? `&camera_id=${cameraId}` : '')),
  notifications: (limit = 50, unseenOnly = false) =>
    req(`/notifications?limit=${limit}${unseenOnly ? '&unseen_only=1' : ''}`),
  seenNotifications: (ids) =>
    req('/notifications/seen', { method: 'POST', body: JSON.stringify({ ids: ids || null }) }),
  clearNotifications: () => req('/notifications/clear', { method: 'POST' }),
  testNotification: (kind = 'blacklist') => req(`/notify/test?kind=${kind}`, { method: 'POST' }),
  gateStatus: () => req('/gate/status'),
  testGate: () => req('/gate/test', { method: 'POST' }),
  openGate: () => req('/gate/open', { method: 'POST' }),
  models: () => req('/models'),
  settings: () => req('/settings'),
  saveSettings: (body) => req('/settings', { method: 'PUT', body: JSON.stringify(body) }),
  resetSettings: () => req('/settings/reset', { method: 'POST' }),
  previewUrl: (id) => withSession(`/api/preview/${id}?t=${Date.now()}`),
  /** Single frame of a camera, for the region editor's canvas. */
  frameUrl: (id) => withSession(`/api/preview/${id}/frame?t=${Date.now()}`),
  /** Wrap a server-built /api/ URL with the session (for anything not from req()). */
  authUrl: withSession,
}

// ------------------------------------------------------------- developer mode
const DEV_KEY = 'alpr.dev'
export const getDevToken = () => sessionStorage.getItem(DEV_KEY) || ''
export const setDevToken = (t) => (t ? sessionStorage.setItem(DEV_KEY, t) : sessionStorage.removeItem(DEV_KEY))
export const clearDevToken = () => sessionStorage.removeItem(DEV_KEY)

/** `/dev` talks to /api/dev with its own short-lived token, never a user session. */
async function devReq(path, opts = {}) {
  const token = getDevToken()
  const res = await fetch('/api/dev' + path, {
    ...opts,
    headers: {
      ...(opts.body && !(opts.body instanceof FormData) ? { 'Content-Type': 'application/json' } : {}),
      ...(token ? { 'X-Dev-Token': token } : {}),
      ...(opts.headers || {}),
    },
  })
  if (res.status === 401) {
    clearDevToken()
    throw new Error('نشست بخش توسعه منقضی شد؛ دوباره وارد شوید')
  }
  if (!res.ok) {
    let msg = res.statusText
    try {
      msg = (await res.json()).detail || msg
    } catch {
      /* keep */
    }
    throw new Error(msg)
  }
  return res.headers.get('content-type')?.includes('json') ? res.json() : res
}

export const devApi = {
  login: (password) => devReq('/login', { method: 'POST', body: JSON.stringify({ password }) }),
  session: () => devReq('/session'),
  info: () => devReq('/info'),
  tables: () => devReq('/tables'),
  rows: (table, limit = 25, offset = 0) =>
    devReq(`/table/${encodeURIComponent(table)}?limit=${limit}&offset=${offset}`),
  insert: (table, values) =>
    devReq(`/table/${encodeURIComponent(table)}`, { method: 'POST', body: JSON.stringify(values) }),
  update: (table, rid, values) =>
    devReq(`/table/${encodeURIComponent(table)}/${rid}`, { method: 'PATCH', body: JSON.stringify(values) }),
  remove: (table, rid) =>
    devReq(`/table/${encodeURIComponent(table)}/${rid}`, { method: 'DELETE' }),
  duplicate: (table, rid) =>
    devReq(`/table/${encodeURIComponent(table)}/${rid}/duplicate`, { method: 'POST' }),
  sql: (sql) => devReq('/sql', { method: 'POST', body: JSON.stringify({ sql }) }),
  clear: (table) => devReq('/clear', { method: 'POST', body: JSON.stringify({ table }) }),
  vacuum: () => devReq('/vacuum', { method: 'POST' }),
  backupUrl: (withDetections = false) =>
    `/api/dev/backup${withDetections ? '?with_detections=1&dev=' : '?dev='}` + encodeURIComponent(getDevToken()),
  restore: async (payload, mode = 'merge') => {
    const res = await fetch(`/api/dev/restore?mode=${mode}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Dev-Token': getDevToken() },
      body: JSON.stringify(payload),
    })
    const body = await res.json().catch(() => ({}))
    if (!res.ok) throw new Error(body.detail || 'بازگردانی انجام نشد')
    return body
  },
}

export function wsUrl() {
  const proto = location.protocol === 'https:' ? 'wss' : 'ws'
  const t = getToken()
  return `${proto}://${location.host}/api/ws` + (t ? '?auth=' + encodeURIComponent(t) : '')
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
