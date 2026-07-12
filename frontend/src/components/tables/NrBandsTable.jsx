import DataTable from './DataTable.jsx'
import { fmtScalar, fmtMod, fmtPowerClass, fmtBandwidths } from '../../utils/format.js'

const COLUMNS = [
  'Band', 'MIMO DL', 'MIMO UL', 'MOD DL', 'MOD UL',
  'BWs DL (MHz)', 'BWs UL (MHz)', 'Power Class', 'Max Uplink Duty Cycle',
]

function NrBandsTable({ nrBands }) {
  const rows = (nrBands || []).map((b) => [
    b.band ?? '-',
    fmtScalar(b.mimoDl),
    fmtScalar(b.mimoUl),
    fmtMod(b.modulationDl),
    fmtMod(b.modulationUl),
    fmtBandwidths(b.bandwidths, 'bandwidthsDl'),
    fmtBandwidths(b.bandwidths, 'bandwidthsUl'),
    fmtPowerClass(b.powerClass),
    b.maxUplinkDutyCycle != null ? String(b.maxUplinkDutyCycle) : '-',
  ])

  return <DataTable title="NR Bands" columns={COLUMNS} rows={rows} emptyLabel="No NR bands" />
}

export default NrBandsTable
