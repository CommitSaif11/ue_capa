// Generic bordered table shell with a sticky header, used by all three
// capability tables so they share one consistent look.
function DataTable({ title, columns, rows, emptyLabel }) {
  return (
    <div className="mb-8">
      <h3 className="text-sm font-semibold text-slate-700 mb-2">{title}</h3>
      <div className="overflow-x-auto border border-slate-200 rounded-md">
        <table className="min-w-full text-sm border-collapse">
          <thead className="sticky top-0 bg-slate-100">
            <tr>
              {columns.map((col) => (
                <th
                  key={col}
                  className="text-left font-medium text-slate-600 px-3 py-2 border-b border-slate-200 whitespace-nowrap"
                >
                  {col}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.length === 0 && (
              <tr>
                <td colSpan={columns.length} className="px-3 py-4 text-center text-slate-400">
                  {emptyLabel || 'No data'}
                </td>
              </tr>
            )}
            {rows.map((row, i) => (
              <tr key={i} className="odd:bg-white even:bg-slate-50 hover:bg-slate-100">
                {row.map((cell, j) => (
                  <td key={j} className="px-3 py-2 border-b border-slate-100 text-slate-700 whitespace-nowrap">
                    {cell}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}

export default DataTable
