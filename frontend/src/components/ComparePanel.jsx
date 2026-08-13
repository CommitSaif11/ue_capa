import { useState } from 'react'
import { API_BASE } from '../config.js'
import CompareSummaryTable from './compare/CompareSummaryTable.jsx'
import CompareChangedTable from './compare/CompareChangedTable.jsx'
import CompareComboColumns from './compare/CompareComboColumns.jsx'
import CompareSection from './compare/CompareSection.jsx'
import CompareUnresolved from './compare/CompareUnresolved.jsx'
import CompareSummaryDashboard from './compare/CompareSummaryDashboard.jsx'

const IE_SECTIONS = [
  { key: 'NR_IEComponents', title: 'IE Components (NR)' },
  { key: 'EUTRA_NR_IEComponents', title: 'IE Components (EUTRA-NR / EN-DC)' },
  { key: 'EUTRA_IEComponents', title: 'IE Components (EUTRA)' },
]

function ComparePanel({ parser }) {
  const [refFile, setRefFile] = useState(null)
  const [dutFile, setDutFile] = useState(null)
  const [loading, setLoading] = useState(false)
  const [exporting, setExporting] = useState(false)
  const [error, setError] = useState(null)
  const [report, setReport] = useState(null)

  const handleCompare = async () => {
    if (!refFile || !dutFile) return
    setLoading(true)
    setError(null)
    setReport(null)

    try {
      const formData = new FormData()
      formData.append('ref_file', refFile)
      formData.append('dut_file', dutFile)

      const res = await fetch(`${API_BASE}/compare-upload`, {
        method: 'POST',
        body: formData,
      })

      const data = await res.json().catch(() => null)

      if (!res.ok) {
        throw new Error((data && data.detail) || `HTTP ${res.status}`)
      }
      if (!data.comparison) {
        throw new Error('Compare produced no report')
      }
      setReport(data.comparison)
    } catch (err) {
      setError(err.message)
    } finally {
      setLoading(false)
    }
  }

  const handleDownloadExcel = async () => {
    if (!report) return
    setExporting(true)
    setError(null)

    try {
      const res = await fetch(`${API_BASE}/export/excel`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(report),
      })

      if (!res.ok) {
        let msg = `HTTP ${res.status}`
        try {
          const data = await res.json()
          msg = data.detail || msg
        } catch (e) {}
        throw new Error(msg)
      }

      const blob = await res.blob()
      let filename = 'capability_comparison.xlsx'
      const disposition = res.headers.get('Content-Disposition')
      if (disposition && disposition.indexOf('filename=') !== -1) {
        const filenameMatch = disposition.match(/filename="?([^"]+)"?/)
        if (filenameMatch && filenameMatch.length >= 2) {
          filename = filenameMatch[1]
        }
      }

      const url = window.URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = filename
      document.body.appendChild(a)
      a.click()
      window.URL.revokeObjectURL(url)
      document.body.removeChild(a)
    } catch (err) {
      setError(`Excel export failed: ${err.message}`)
    } finally {
      setExporting(false)
    }
  }

  if (parser === 'llm') {
    return (
      <div className="rounded-md border border-amber-200 bg-amber-50 text-amber-800 text-sm px-4 py-3">
        Ref vs DUT comparison isn't available on the LLM path yet — there's no
        backend endpoint that runs the LLM extractor on both uploaded files
        and diffs them. It's also not a priority: the LLM extractor's
        single-file output is already known to be unreliable (see the LLM
        results in Single Log mode), so a ref/DUT diff built on top of it
        wouldn't be trustworthy either. Use the deterministic parser for
        comparisons.
      </div>
    )
  }

  return (
    <div>
      <div className="flex flex-col sm:flex-row items-start sm:items-center gap-4 mb-6">
        <label className="flex flex-col gap-1 text-sm text-slate-600">
          Reference log
          <input
            type="file"
            accept=".txt"
            onChange={(e) => setRefFile(e.target.files?.[0] || null)}
            className="text-sm text-slate-600 file:mr-3 file:py-1.5 file:px-3 file:rounded-md file:border-0 file:bg-slate-200 file:text-slate-700 file:text-sm hover:file:bg-slate-300"
          />
        </label>
        <label className="flex flex-col gap-1 text-sm text-slate-600">
          DUT log
          <input
            type="file"
            accept=".txt"
            onChange={(e) => setDutFile(e.target.files?.[0] || null)}
            className="text-sm text-slate-600 file:mr-3 file:py-1.5 file:px-3 file:rounded-md file:border-0 file:bg-slate-200 file:text-slate-700 file:text-sm hover:file:bg-slate-300"
          />
        </label>
        <div className="flex gap-2 sm:self-end">
          <button
            onClick={handleCompare}
            disabled={!refFile || !dutFile || loading}
            className="px-4 py-1.5 rounded-md bg-slate-800 text-white text-sm font-medium disabled:opacity-40 disabled:cursor-not-allowed hover:bg-slate-700"
          >
            {loading ? 'Comparing...' : 'Compare'}
          </button>

          {report && (
            <button
              onClick={handleDownloadExcel}
              disabled={exporting}
              className="px-4 py-1.5 rounded-md bg-emerald-600 text-white text-sm font-medium disabled:opacity-40 disabled:cursor-not-allowed hover:bg-emerald-500"
            >
              {exporting ? 'Exporting...' : 'Download Excel'}
            </button>
          )}
        </div>
      </div>

      {error && (
        <p className="text-red-600 font-mono text-sm mb-6 whitespace-pre-wrap">Error: {error}</p>
      )}

      {report && (
        <div>
          <CompareSummaryDashboard dashboardSummary={report.dashboard_summary} />

          <CompareSummaryTable summary={report.summary} />

          <div className="mb-8">
            <h3 className="text-sm font-semibold text-slate-700 mb-2">NR Bands</h3>
            {(report.nrBands?.only_ref?.length > 0 || report.nrBands?.only_dut?.length > 0) && (
              <p className="text-xs text-slate-500 mb-2">
                {report.nrBands.only_ref.length > 0 && (
                  <>Lost by DUT: <span className="font-mono">{report.nrBands.only_ref.join(', ')}</span>. </>
                )}
                {report.nrBands.only_dut.length > 0 && (
                  <>Gained by DUT: <span className="font-mono">{report.nrBands.only_dut.join(', ')}</span>.</>
                )}
              </p>
            )}
            <CompareChangedTable title="Field-level changes" changed={report.nrBands?.changed} />
          </div>

          <CompareComboColumns title="NR CA" section={report.nrca} />
          <CompareComboColumns title="ENDC" section={report.endc} />

          <CompareSection title="LTE CA" section={report.lteca} />
          <CompareSection title="LTE Bands" section={report.lteBands} />
          <CompareSection title="NR NSA Bands (EUTRA)" section={report.nrNsaBandsEutra} />

          {IE_SECTIONS.map(({ key, title }) => (
            report[key] ? <CompareSection key={key} title={title} section={report[key]} /> : null
          ))}

          <CompareUnresolved
            unresolvedBandwidths={report.unresolved_bandwidths}
            notes={report.meta?.notes}
          />
        </div>
      )}
    </div>
  )
}

export default ComparePanel
