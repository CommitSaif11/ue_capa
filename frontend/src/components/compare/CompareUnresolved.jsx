function CompareUnresolved({ unresolvedBandwidths, notes }) {
  const bands = unresolvedBandwidths || []
  const noteList = notes || []

  if (!bands.length && !noteList.length) return null

  return (
    <div className="mb-8 rounded-md border border-slate-200 bg-slate-50 px-4 py-3">
      <h3 className="text-sm font-semibold text-slate-700 mb-2">Unresolved Bandwidths</h3>
      <p className="text-sm text-slate-600 mb-2">
        {bands.length
          ? `Bands with no decodable bandwidth signature on either side: ${bands.join(', ')}`
          : 'None.'}
      </p>
      {noteList.map((note, i) => (
        <p key={i} className="text-xs text-slate-500 italic">{note}</p>
      ))}
    </div>
  )
}

export default CompareUnresolved
