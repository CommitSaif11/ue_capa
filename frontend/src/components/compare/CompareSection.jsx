import CompareComboColumns from './CompareComboColumns.jsx'

// For sections where an "Identical" shortcut applies (lteca, lteBands,
// nrNsaBandsEutra): if there's nothing to report, show a one-line badge
// instead of three empty columns.
function CompareSection({ title, section }) {
  const both = section?.both || []
  const onlyRef = section?.only_ref || []
  const onlyDut = section?.only_dut || []
  const changed = section?.changed || []

  const isIdentical = onlyRef.length === 0 && onlyDut.length === 0 && changed.length === 0

  if (isIdentical) {
    return (
      <div className="mb-8">
        <h3 className="text-sm font-semibold text-slate-700 mb-2">{title}</h3>
        <div className="rounded-md border border-green-200 bg-green-50 text-green-700 text-sm px-4 py-3">
          Identical — {both.length} entries in both
        </div>
      </div>
    )
  }

  return <CompareComboColumns title={title} section={section} />
}

export default CompareSection
