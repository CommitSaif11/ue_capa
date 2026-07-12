import { useState } from 'react'
import { API_BASE } from '../config.js'
import LteBandsTable from './tables/LteBandsTable.jsx'
import NrBandsTable from './tables/NrBandsTable.jsx'
import NrCaTable from './tables/NrCaTable.jsx'

function SingleLogPanel({ parser }) {
  const [file, setFile] = useState(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState(null)
  const [cap, setCap] = useState(null)
  const [llmBands, setLlmBands] = useState(null)

  const handleParse = async () => {
    if (!file) return
    setLoading(true)
    setError(null)
    setCap(null)
    setLlmBands(null)

    try {
      const formData = new FormData()
      formData.append('file', file)

      const endpoint = parser === 'llm' ? '/run-upload-llm' : '/run-upload'
      const res = await fetch(`${API_BASE}${endpoint}`, {
        method: 'POST',
        body: formData,
      })

      const data = await res.json().catch(() => null)

      if (!res.ok) {
        throw new Error((data && (data.detail || data.error)) || `HTTP ${res.status}`)
      }
      if (data.error) {
        throw new Error(data.error)
      }

      if (parser === 'llm') {
        setLlmBands(data.nrBands || [])
        return
      }

      const parsedCap = data.output?.capabilitiesList?.[0]
      if (!parsedCap) {
        throw new Error('Pipeline produced no output — file may be in an unsupported format')
      }
      setCap(parsedCap)
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  if (parser === 'llm') {
    return (
      <div>
        <div className="flex items-center gap-3 mb-6">
          <input
            type="file"
            accept=".txt"
            onChange={(e) => setFile(e.target.files?.[0] || null)}
            className="text-sm text-slate-600 file:mr-3 file:py-1.5 file:px-3 file:rounded-md file:border-0 file:bg-slate-200 file:text-slate-700 file:text-sm hover:file:bg-slate-300"
          />
          <button
            onClick={handleParse}
            disabled={!file || loading}
            className="px-4 py-1.5 rounded-md bg-slate-800 text-white text-sm font-medium disabled:opacity-40 disabled:cursor-not-allowed hover:bg-slate-700"
          >
            {loading ? 'Parsing...' : 'Parse'}
          </button>
        </div>

        {error && (
          <p className="text-red-600 font-mono text-sm mb-6 whitespace-pre-wrap">Error: {error}</p>
        )}

        {llmBands && (
          <div>
            <div className="rounded-md border border-amber-200 bg-amber-50 text-amber-800 text-sm px-4 py-3 mb-4 space-y-2">
              <p className="font-medium">
                LLM + RAG extraction — demonstration only, not authoritative.
              </p>
              <p>
                This shows why an LLM is unsuitable for zero-loss UE capability parsing. On
                Sample4 NR bands, the LLM produced 6 incorrect values, fabricated 3 fields, and
                silently dropped 19 fields (28 field-level errors) versus 0 for the
                deterministic parser. It also cannot resolve featureSetCombination index
                references across the log, so NR-CA/EN-DC combinations are not recoverable this
                way. The deterministic parser (default) is the correct, verified output.
              </p>
            </div>
            <NrBandsTable nrBands={llmBands} />
            <div className="rounded-md border border-slate-200 bg-slate-50 text-slate-500 text-sm px-4 py-3 mb-4">
              LTE Bands: Not available via LLM path
            </div>
            <div className="rounded-md border border-slate-200 bg-slate-50 text-slate-500 text-sm px-4 py-3">
              NR CA: Not available via LLM path
            </div>
          </div>
        )}
      </div>
    )
  }

  return (
    <div>
      <div className="flex items-center gap-3 mb-6">
        <input
          type="file"
          accept=".txt"
          onChange={(e) => setFile(e.target.files?.[0] || null)}
          className="text-sm text-slate-600 file:mr-3 file:py-1.5 file:px-3 file:rounded-md file:border-0 file:bg-slate-200 file:text-slate-700 file:text-sm hover:file:bg-slate-300"
        />
        <button
          onClick={handleParse}
          disabled={!file || loading}
          className="px-4 py-1.5 rounded-md bg-slate-800 text-white text-sm font-medium disabled:opacity-40 disabled:cursor-not-allowed hover:bg-slate-700"
        >
          {loading ? 'Parsing...' : 'Parse'}
        </button>
      </div>

      {error && (
        <p className="text-red-600 font-mono text-sm mb-6 whitespace-pre-wrap">Error: {error}</p>
      )}

      {cap && (
        <div>
          <LteBandsTable lteBands={cap.lteBands} />
          <NrBandsTable nrBands={cap.nrBands} />
          <NrCaTable nrca={cap.nrca} />
        </div>
      )}
    </div>
  )
}

export default SingleLogPanel
