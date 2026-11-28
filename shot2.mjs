import { chromium } from 'playwright'
const b = await chromium.launch()
const p = await (await b.newContext({ viewport: { width: 1440, height: 1100 } })).newPage()
const bad = []
p.on('response', (r) => { if (r.status() >= 400) bad.push(`${r.status()} ${r.url().slice(0,80)}`) })
p.on('pageerror', (e) => bad.push('PAGEERROR ' + e.message))
const api = await (await p.request.get('http://127.0.0.1:8088/api/detections?limit=1')).json()
const id = api.items[0].id
await p.goto('http://127.0.0.1:8088/detection/' + id, { waitUntil: 'networkidle' })
await p.waitForTimeout(1500)
await p.screenshot({ path: 'shots/detail.png', fullPage: true })
await p.goto('http://127.0.0.1:8088/detections', { waitUntil: 'networkidle' })
await p.waitForTimeout(1200)
await p.screenshot({ path: 'shots/det2.png', clip: { x: 0, y: 0, width: 1440, height: 620 } })
console.log('detail id', id, '| http errors:', bad.length ? bad : 'none')
await b.close()
