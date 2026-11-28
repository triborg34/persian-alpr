import { useEffect, useRef, useState } from 'react'
import { api, toFa } from '../api'

const HIST = 40

function Gauge({ label, percent, value, unit, tone = 'teal', sub }) {
  const pct = Math.max(0, Math.min(100, Number(percent) || 0))
  const color = pct > 90 ? 'var(--red)' : pct > 75 ? 'var(--amber)' : 'var(--teal)'
  return (
    <div className="gauge">
      <div className="gauge-top">
        <span className="gauge-label">{label}</span>
        <span className="gauge-value" style={{ color }}>
          {value}
          <small>{unit}</small>
        </span>
      </div>
      <div className="gauge-track">
        <div className="gauge-fill" style={{ width: `${pct}%`, background: color }} />
      </div>
      {sub && <div className="gauge-sub">{sub}</div>}
    </div>
  )
}

function Spark({ data, color = 'var(--teal)' }) {
  const w = 100
  const h = 28
  if (!data.length) return <svg className="spark" viewBox={`0 0 ${w} ${h}`} />
  const max = Math.max(1, ...data)
  const pts = data
    .map((v, i) => `${(i / Math.max(1, data.length - 1)) * w},${h - (v / max) * (h - 3) - 1}`)
    .join(' ')
  return (
    <svg className="spark" viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none">
      <polyline points={pts} fill="none" stroke={color} strokeWidth="1.6" strokeLinejoin="round" />
    </svg>
  )
}

export default function SystemPanel() {
  const [s, setS] = useState(null)
  const [cpuHist, setCpuHist] = useState([])
  const [ramHist, setRamHist] = useState([])
  const [err, setErr] = useState('')
  const timer = useRef(null)

  const load = () =>
    api
      .system()
      .then((d) => {
        setS(d)
        setErr('')
        if (d?.available) {
          setCpuHist((h) => [...h, d.cpu.percent].slice(-HIST))
          setRamHist((h) => [...h, d.memory.percent].slice(-HIST))
        }
      })
      .catch((e) => setErr(e.message))

  useEffect(() => {
    load()
    timer.current = setInterval(load, 3000)
    return () => clearInterval(timer.current)
  }, [])

  if (err) return <div className="card"><div className="err">{err}</div></div>
  if (!s) return <div className="card"><div className="empty">در حال خواندن وضعیت سیستم…</div></div>
  if (!s.available) return <div className="card"><div className="empty">psutil نصب نیست — <code>pip install psutil</code></div></div>

  const up = s.uptime_s
  const uptime = `${toFa(Math.floor(up / 3600))}:${toFa(String(Math.floor((up % 3600) / 60)).padStart(2, '0'))}`
  const cores = s.cpu.cores || []

  return (
    <div className="card">
      <div className="spread" style={{ marginBottom: 12 }}>
        <div className="section-title">وضعیت سیستم</div>
        <span className="muted" style={{ fontSize: 11.5 }}>
          {s.cpu.count} هسته · بار {toFa(s.cpu.load?.[0] ?? 0)} · مدت اجرا {uptime}
        </span>
      </div>

      <div className="sys-grid">
        <div className="sys-cell">
          <div className="sys-head">
            <span>پردازنده</span>
            <b>{toFa(s.cpu.percent)}٪</b>
          </div>
          <Spark data={cpuHist} />
          <div className="corebars">
            {(cores.length ? cores : [s.cpu.percent]).map((c, i) => (
              <div className="corebar" key={i} title={`هسته ${toFa(i + 1)}: ${toFa(Math.round(c))}٪`}>
                <div style={{ height: `${Math.max(3, c)}%`, background: c > 85 ? 'var(--red)' : c > 65 ? 'var(--amber)' : 'var(--teal)' }} />
              </div>
            ))}
          </div>
        </div>

        <div className="sys-cell">
          <div className="sys-head">
            <span>حافظه</span>
            <b>{toFa(s.memory.used_gb)} / {toFa(s.memory.total_gb)} GB</b>
          </div>
          <Spark data={ramHist} color="#8c6ee0" />
          <Gauge label="مصرف رم" percent={s.memory.percent} value={toFa(s.memory.percent)} unit="٪" />
          <Gauge label="سواپ" percent={s.swap.percent} value={toFa(s.swap.percent)} unit="٪" />
        </div>

        <div className="sys-cell">
          <Gauge
            label="دیسک"
            percent={s.disk.percent}
            value={toFa(s.disk.percent)}
            unit="٪"
            sub={`${toFa(s.disk.used_gb)} از ${toFa(s.disk.total_gb)} GB`}
          />
          <Gauge label="پردازش این سرویس" percent={Math.min(100, s.process.cpu_percent)} value={toFa(s.process.cpu_percent)} unit="٪" sub={`${toFa(s.process.rss_mb)} مگابایت رم`} />
          <div className="gauge-sub" style={{ marginTop: 6 }}>
            رشته‌های فعال: {toFa(s.process.threads)} · دوربین: {toFa((s.cameras || []).filter((c) => c.status === 'online').length)}
          </div>
        </div>

        {(s.gpu?.length > 0 || s.temps?.length > 0) && (
          <div className="sys-cell">
            {s.gpu?.map((g, i) => (
              <Gauge key={i} label={`GPU ${g.name}`} percent={g.util} value={toFa(Math.round(g.util))} unit="٪"
                sub={`رم ${toFa(Math.round(g.mem_used_mb))}/${toFa(Math.round(g.mem_total_mb))} MB · ${toFa(Math.round(g.temp_c))}°C`} />
            ))}
            {s.temps?.slice(0, 3).map((t, i) => (
              <Gauge
                key={i}
                label={`دما · ${t.chip}`}
                percent={Math.min(100, t.c)}
                value={toFa(Math.round(t.c))}
                unit="°C"
                tone={t.c > 75 ? 'red' : 'teal'}
              />
            ))}
          </div>
        )}
      </div>
    </div>
  )
}
