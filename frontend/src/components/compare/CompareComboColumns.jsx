function ColumnList({ label, items, tint }) {
  const tints = {
    neutral: 'border-slate-200 bg-slate-50',
    red: 'border-red-200 bg-red-50',
    green: 'border-green-200 bg-green-50',
  }
  return (
    <div className={`flex-1 min-w-0 border rounded-md p-3 ${tints[tint]}`}>
      <div className="text-xs font-semibold text-slate-600 mb-2">{label} ({items.length})</div>
      {items.length === 0 ? (
        <div className="text-xs text-slate-400">None</div>
      ) : (
        <ul className="text-xs font-mono text-slate-700 space-y-1 max-h-64 overflow-y-auto">
          {items.map((item) => (
            <li key={item} className="break-all">{item}</li>
          ))}
        </ul>
      )}
    </div>
  )
}

// Renders a section's both / only_ref / only_dut key lists side by side.
function CompareComboColumns({ title, section }) {
  const both = section?.both || []
  const onlyRef = section?.only_ref || []
  const onlyDut = section?.only_dut || []

  return (
    <div className="mb-8">
      <h3 className="text-sm font-semibold text-slate-700 mb-2">{title}</h3>
      <div className="flex flex-col sm:flex-row gap-3">
        <ColumnList label="Supported by both" items={both} tint="neutral" />
        <ColumnList label="Only in Reference" items={onlyRef} tint="red" />
        <ColumnList label="Only in DUT" items={onlyDut} tint="green" />
      </div>
    </div>
  )
}

export default CompareComboColumns
