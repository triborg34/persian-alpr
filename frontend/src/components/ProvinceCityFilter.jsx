import { useEffect, useMemo, useState } from 'react'
import { api } from '../api'

/**
 * Province -> city (sub-region) filter driven by models/plate_data.json.
 *
 * Picking a province narrows the city list to that province only; picking no
 * province leaves every city selectable. If the data file is missing the two
 * selects simply stay empty and the filter falls back to "all".
 */
export default function ProvinceCityFilter({ province, city, onChange }) {
  const [data, setData] = useState({ provinces: [], available: false })
  const [loading, setLoading] = useState(true)

  useEffect(() => {
    api.plateData()
      .then((d) => setData({ provinces: d.provinces || [], available: !!d.available }))
      .catch(() => setData({ provinces: [], available: false }))
      .finally(() => setLoading(false))
  }, [])

  const cities = useMemo(() => {
    if (province) {
      const hit = data.provinces.find((p) => p.name === province)
      return hit ? hit.areas : []
    }
    const all = new Set()
    data.provinces.forEach((p) => p.areas.forEach((a) => all.add(a)))
    return [...all].sort()
  }, [data.provinces, province])

  const setProvince = (name) => {
    // a city from the previous province is no longer valid
    const stillValid = !name || citiesOf(data.provinces, name).includes(city)
    onChange({ province: name, city: stillValid ? city : '' })
  }

  return (
    <>
      <div className="field" style={{ minWidth: 150 }}>
        <label>استان</label>
        <select className="input" value={province || ''} onChange={(e) => setProvince(e.target.value)}
                disabled={loading}>
          <option value="">همه استان‌ها</option>
          {data.provinces.map((p) => <option key={p.name} value={p.name}>{p.name}</option>)}
        </select>
      </div>
      <div className="field" style={{ minWidth: 150 }}>
        <label>شهرستان</label>
        <select className="input" value={city || ''} onChange={(e) => onChange({ province, city: e.target.value })}
                disabled={loading || cities.length === 0}>
          <option value="">{province ? 'همه شهرستان‌ها' : 'همه شهرها'}</option>
          {cities.map((c) => <option key={c} value={c}>{c}</option>)}
        </select>
        {!loading && !data.available && (
          <div className="hint">plate_data.json موجود نیست؛ فیلتر شهرستان خالی است.</div>
        )}
      </div>
    </>
  )
}

function citiesOf(provinces, name) {
  const hit = provinces.find((p) => p.name === name)
  return hit ? hit.areas : []
}
