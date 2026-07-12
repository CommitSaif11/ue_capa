import DataTable from './DataTable.jsx'
import { comboSide, fmtBcs } from '../../utils/format.js'

const COLUMNS = [
  'NR DL', 'MIMO DL', 'MOD DL', 'SCS DL (kHz)', 'BW DL (MHz)',
  'NR UL', 'MIMO UL', 'MOD UL', 'SCS UL (kHz)', 'BW UL (MHz)',
  'BCS',
]

function NrCaTable({ nrca }) {
  const rows = (nrca || []).map((row) => {
    const dl = comboSide(row.components, 'Dl')
    const ul = comboSide(row.components, 'Ul')
    return [
      dl.combo, dl.mimo, dl.mod, dl.scs, dl.bw,
      ul.combo, ul.mimo, ul.mod, ul.scs, ul.bw,
      fmtBcs(row.bcs),
    ]
  })

  return <DataTable title="NR CA Combinations" columns={COLUMNS} rows={rows} emptyLabel="No NR CA combinations" />
}

export default NrCaTable
