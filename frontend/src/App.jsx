import { useState } from 'react'
import ModeTabs from './components/ModeTabs.jsx'
import ParserToggle from './components/ParserToggle.jsx'
import SingleLogPanel from './components/SingleLogPanel.jsx'
import ComparePanel from './components/ComparePanel.jsx'

function App() {
  const [mode, setMode] = useState('single')
  const [parser, setParser] = useState('deterministic')

  return (
    <div className="min-h-screen bg-slate-50 p-8">
      <h1 className="text-2xl font-bold text-slate-800 mb-6">UE Capability Parser</h1>

      <ModeTabs mode={mode} onChange={setMode} />
      <ParserToggle parser={parser} onChange={setParser} />

      {mode === 'single' && <SingleLogPanel parser={parser} />}
      {mode === 'compare' && <ComparePanel parser={parser} />}
    </div>
  )
}

export default App
