const TABLE_ORDER = ['bands', 'ca_combos', 'ie_components']

function countCell(n, tint) {
  const tints = {
    red: 'bg-red-50 text-red-700',
    amber: 'bg-amber-50 text-amber-700',
    green: 'bg-green-50 text-green-700',
  }
  const cls = n > 0 ? tints[tint] : 'text-slate-500'
  return <td className={`px-3 py-2 border-b border-slate-100 text-center font-mono ${cls}`}>{n}</td>
}

// Renders the three dashboard summary tables (Bands / CA Combos / IE Components)
// from compare_devices.py's `dashboard_summary`, each row a Present/NotPresent/New count.
function CompareSummaryDashboard({ dashboardSummary }) {
  if (!dashboardSummary) return null

  const tables = TABLE_ORDER.map((key) => dashboardSummary[key]).filter(Boolean)
  if (tables.length === 0) return null

  return (
    <div className="mb-8">
      <h3 className="text-sm font-semibold text-slate-700 mb-2">Dashboard Summary</h3>
      <div className="flex flex-col md:flex-row gap-4">
        {tables.map((table) => (
          <div key={table.title} className="flex-1 min-w-0 overflow-x-auto border border-slate-200 rounded-md">
            <table className="min-w-full text-sm border-collapse">
              <thead className="bg-slate-100">
                <tr>
                  <th colSpan={4} className="text-left font-semibold text-slate-700 px-3 py-2 border-b border-slate-200">
                    {table.title}
                  </th>
                </tr>
                <tr>
                  {['Category', 'Present', 'NotPresent', 'New'].map((h) => (
                    <th key={h} className="text-left font-medium text-slate-600 px-3 py-2 border-b border-slate-200 whitespace-nowrap">
                      {h}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {Object.entries(table.rows || {}).map(([category, counts]) => (
                  <tr key={category} className="odd:bg-white even:bg-slate-50">
                    <td className="px-3 py-2 border-b border-slate-100 text-slate-700 font-medium whitespace-nowrap">
                      {category}
                    </td>
                    {countCell(counts.Present || 0, 'green')}
                    {countCell(counts.NotPresent || 0, 'red')}
                    {countCell(counts.New || 0, 'amber')}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ))}
      </div>
    </div>
  )
}

export default CompareSummaryDashboard
