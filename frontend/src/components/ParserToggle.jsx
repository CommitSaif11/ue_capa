function ParserToggle({ parser, onChange }) {
  return (
    <div className="flex items-center gap-4 mb-4">
      <span className="text-sm font-medium text-slate-600">Parser:</span>
      <label className="flex items-center gap-1.5 text-sm text-slate-700 cursor-pointer">
        <input
          type="radio"
          name="parser"
          value="deterministic"
          checked={parser === 'deterministic'}
          onChange={() => onChange('deterministic')}
        />
        Deterministic
      </label>
      <label className="flex items-center gap-1.5 text-sm text-slate-700 cursor-pointer">
        <input
          type="radio"
          name="parser"
          value="llm"
          checked={parser === 'llm'}
          onChange={() => onChange('llm')}
        />
        LLM
      </label>
    </div>
  )
}

export default ParserToggle
