import DataTable from './DataTable.jsx'
import { fmtScalar, fmtMod, fmtPowerClass, fmtBool, fmtExtra } from '../../utils/format.js'

const COLUMNS = [
  'Band', 'MIMO DL', 'MOD DL', 'MIMO UL', 'MOD UL',
  'Power Class', 'halfDuplex', 'v1250 dl-256QAM', 'v1250 ul-64QAM',
]

function LteBandsTable({ lteBands }) {
  const rows = (lteBands || []).map((b) => {
    const extras = b.extras || {}
    return [
      b.band ?? '-',
      fmtScalar(b.mimoDl),
      fmtMod(b.modulationDl),
      fmtScalar(b.mimoUl),
      fmtMod(b.modulationUl),
      fmtPowerClass(b.powerClass),
      fmtBool(extras.halfDuplex),
      fmtExtra(extras['v1250_dl-256QAM-r12']),
      fmtExtra(extras['v1250_ul-64QAM-r12']),
    ]
  })

  return <DataTable title="LTE Bands" columns={COLUMNS} rows={rows} emptyLabel="No LTE bands" />
}

export default LteBandsTable
