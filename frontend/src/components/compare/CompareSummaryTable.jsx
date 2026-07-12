const SECTION_LABELS = {
  nrBands: 'NR Bands',
  lteBands: 'LTE Bands',
  nrNsaBandsEutra: 'NR NSA Bands (EUTRA)',
  nrca: 'NR CA',
  lteca: 'LTE CA',
  endc: 'ENDC',
}

const SECTION_ORDER = ['nrBands', 'lteBands', 'nrNsaBandsEutra', 'nrca', 'lteca', 'endc']

function countCell(n, tint) {
  const tints = {
    red: 'bg-red-50 text-red-700',
    green: 'bg-green-50 text-green-700',
    amber: 'bg-amber-50 text-amber-700',
  }
  const cls = n > 0 ? tints[tint] : 'text-slate-500'
  return <td className={`px-3 py-2 border-b border-slate-100 text-center font-mono ${cls}`}>{n}</td>
}

function CompareSummaryTable({ summary }) {
  const sections = SECTION_ORDER.filter((s) => summary[s])

  return (
    <div className="mb-8">
      <h3 className="text-sm font-semibold text-slate-700 mb-2">Summary</h3>
      <div className="overflow-x-auto border border-slate-200 rounded-md">
        <table className="min-w-full text-sm border-collapse">
          <thead className="sticky top-0 bg-slate-100">
            <tr>
              {['Section', 'Both', 'Only in Reference (lost)', 'Only in DUT (gained)', 'Changed'].map((h) => (
                <th key={h} className="text-left font-medium text-slate-600 px-3 py-2 border-b border-slate-200 whitespace-nowrap">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {sections.map((s) => {
              const row = summary[s]
              return (
                <tr key={s} className="odd:bg-white even:bg-slate-50">
                  <td className="px-3 py-2 border-b border-slate-100 text-slate-700 font-medium whitespace-nowrap">
                    {SECTION_LABELS[s] || s}
                  </td>
                  <td className="px-3 py-2 border-b border-slate-100 text-center font-mono text-slate-600">{row.both}</td>
                  {countCell(row.only_ref, 'red')}
                  {countCell(row.only_dut, 'green')}
                  {countCell(row.changed, 'amber')}
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>
    </div>
  )
}

export default CompareSummaryTable
