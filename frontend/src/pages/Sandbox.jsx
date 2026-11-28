import { useEffect, useRef, useState } from 'react'
import { api, toFa } from '../api'
import { PlateChip } from './Dashboard.jsx'

export default function Sandbox() {
  const [result, setResult] = useState(null)
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [annotated, setAnnotated] = useState(null)
  const [preview, setPreview] = useState(null)
  const [model, setModel] = useState(null)
  const fileRef = useRef(null)

  useEffect(() => {
    api
      .models()
      .then((r) => setModel((r.items || []).find((m) => m.id === r.active) || null))
      .catch(() => {})
  }, [])

  const run = async (file) => {
    setBusy(true)
    setErr('')
    setResult(null)
    try {
      setPreview(URL.createObjectURL(file))
      const [r, blob] = await Promise.all([api.recognize(file, false), api.recognizeAnnotated(file)])
      setResult(r)
      setAnnotated(URL.createObjectURL(blob))
    } catch (e) {
      setErr(e.message)
    } finally {
      setBusy(false)
    }
  }

  const onPick = (e) => {
    const f = e.target.files?.[0]
    if (f) run(f)
  }

  const onDrop = (e) => {
    e.preventDefault()
    const f = e.dataTransfer.files?.[0]
    if (f) run(f)
  }

  return (
    <>
      <div
        className="dropzone"
        onClick={() => fileRef.current?.click()}
        onDragOver={(e) => e.preventDefault()}
        onDrop={onDrop}
      >
        {busy ? 'در حال پردازش…' : 'تصویر خودرو را اینجا رها کنید یا کلیک کنید (JPG / PNG)'}
        <input ref={fileRef} type="file" accept="image/*" hidden onChange={onPick} />
      </div>

      {err && <div className="err" style={{ marginTop: 14 }}>{err}</div>}
      {model && (
        <div className="pill" style={{ marginTop: 12 }}>
          مدل فعال OCR: <b style={{ marginInlineStart: 6 }}>{model.label}</b>
        </div>
      )}

      {result && (
        <>
          <div className="grid cards-3" style={{ marginTop: 16 }}>
            <div className="card">
              <div className="stat-label">تعداد پلاک یافت‌شده</div>
              <div className="stat-value">{toFa(result.count)}</div>
            </div>
            <div className="card">
              <div className="stat-label">زمان پردازش</div>
              <div className="stat-value">{toFa(Math.round(result.latency_ms))} <span style={{ fontSize: 14 }}>ms</span></div>
            </div>
            <div className="card">
              <div className="stat-label">وضوح خواندن (OCR)</div>
              <div className="stat-value">
                {result.detections[0] ? toFa(Math.round(result.detections[0].ocr_conf * 100)) + '%' : '—'}
              </div>
            </div>
          </div>

          <div className="grid cards-2" style={{ marginTop: 14 }}>
            <div className="card">
              <div className="section-title" style={{ marginBottom: 10 }}>تصویر اصلی</div>
              {preview && <img src={preview} alt="" style={{ width: '100%', borderRadius: 10 }} />}
            </div>
            <div className="card">
              <div className="section-title" style={{ marginBottom: 10 }}>کادر تشخیص</div>
              {annotated && <img src={annotated} alt="" style={{ width: '100%', borderRadius: 10 }} />}
            </div>
          </div>

          <div className="section-head">
            <div className="section-title">جزئیات پلاک</div>
          </div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>پلاک</th>
                  <th>کد استان</th>
                  <th>استان</th>
                  <th>کاربری</th>
                  <th>اعتماد تشخیص</th>
                  <th>اعتماد OCR</th>
                  <th>وضعیت ساختار</th>
                </tr>
              </thead>
              <tbody>
                {result.detections.map((d, i) => (
                  <tr key={i}>
                    <td><PlateChip d={d} /></td>
                    <td className="mono muted">{toFa(d.region)}</td>
                    <td><span className="tag tl">{d.province}</span></td>
                    <td><span className="tag">{d.usage}</span></td>
                    <td className="mono muted">{toFa(Math.round(d.det_conf * 100))}%</td>
                    <td className="mono muted">{toFa(Math.round(d.ocr_conf * 100))}%</td>
                    <td>{d.valid ? <span className="tag green">صحیح</span> : <span className="tag amber">ناقص</span>}</td>
                  </tr>
                ))}
                {result.detections.length === 0 && (
                  <tr><td colSpan={7}><div className="empty">پلاکی تشخیص داده نشد — تصویر واضح‌تر یا بزرگ‌تر امتحان کنید</div></td></tr>
                )}
              </tbody>
            </table>
          </div>
        </>
      )}

      {!result && !busy && (
        <div className="card" style={{ marginTop: 16 }}>
          <div className="section-title">نکات دقت</div>
          <div className="hint">
            بهترین نتیجه با تصاویری به دست می‌آید که پلاک در آن‌ها حداقل ۸۰ پیکسل عرض دارد.
            برای تصاویر شبانه یا پلاک‌های خیلی دور، تقویت روشنایی به‌صورت خودکار انجام می‌شود اما
            رزولوشن دوربین مهم‌ترین عامل است.
          </div>
        </div>
      )}
    </>
  )
}
