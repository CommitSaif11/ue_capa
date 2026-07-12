import DataTable from '../tables/DataTable.jsx'
import { fmtChangedValue } from '../../utils/format.js'

const COLUMNS = ['Band', 'Field', 'Reference', 'DUT']

// Renders a compare_devices "changed" list: [{ band, field, ref, dut }, ...]
function CompareChangedTable({ title, changed }) {
  const rows = (changed || []).map((c) => [
    c.band ?? '-',
    c.field ?? '-',
    fmtChangedValue(c.field, c.ref),
    fmtChangedValue(c.field, c.dut),
  ])

  return <DataTable title={title} columns={COLUMNS} rows={rows} emptyLabel="No field-level differences" />
}

export default CompareChangedTable
