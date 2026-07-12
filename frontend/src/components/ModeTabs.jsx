const MODES = [
  { key: 'single', label: 'Single Log' },
  { key: 'compare', label: 'Compare (REF vs DUT)' },
]

function ModeTabs({ mode, onChange }) {
  return (
    <div className="flex gap-2 mb-4 border-b border-slate-200">
      {MODES.map((m) => (
        <button
          key={m.key}
          onClick={() => onChange(m.key)}
          className={`px-4 py-2 text-sm font-medium border-b-2 -mb-px transition-colors ${
            mode === m.key
              ? 'border-slate-800 text-slate-900'
              : 'border-transparent text-slate-500 hover:text-slate-700'
          }`}
        >
          {m.label}
        </button>
      ))}
    </div>
  )
}

export default ModeTabs
