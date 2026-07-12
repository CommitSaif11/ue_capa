// Small formatting helpers shared by the capability tables.
// Every helper is defensive: missing/null input renders as "-" instead of throwing.

const DASH = '-'

// Many fields come as either a raw scalar or a { type: 'single'|'multi', value } wrapper.
export function val(x) {
  if (x == null) return undefined
  if (typeof x === 'object' && !Array.isArray(x) && 'value' in x) return x.value
  return x
}

export function fmtScalar(x) {
  const v = val(x)
  if (v == null || v === '') return DASH
  if (Array.isArray(v)) return v.length ? v.join(', ') : DASH
  return String(v)
}

const MOD_LABELS = {
  qam256: '256 QAM',
  qam64: '64 QAM',
  qam16: '16 QAM',
  qpsk: 'QPSK',
}

export function fmtMod(m) {
  const v = val(m)
  if (v == null || v === '') return DASH
  return MOD_LABELS[v] || String(v)
}

export function fmtPowerClass(pc) {
  if (!pc) return DASH
  const match = /^pc(\d+)$/i.exec(pc)
  return match ? match[1] : String(pc)
}

export function fmtBool(b) {
  if (b == null) return DASH
  return b ? 'Yes' : 'No'
}

export function fmtExtra(v) {
  if (v == null || v === '') return DASH
  return String(v)
}

// bandwidths: [{ scs, bandwidthsDl: [...], bandwidthsUl: [...] }]
export function fmtBandwidths(bandwidths, key) {
  if (!bandwidths || !bandwidths.length) return DASH
  const lines = bandwidths
    .map((b) => {
      const list = b[key]
      if (!list || !list.length) return null
      return `${b.scs}kHz: ${list.join(', ')}`
    })
    .filter(Boolean)
  return lines.length ? lines.join(' | ') : DASH
}

export function fmtBcs(bcs) {
  const v = val(bcs)
  if (v == null || v === '') return DASH
  if (Array.isArray(v)) return v.length ? v.join(', ') : DASH
  return String(v)
}

// Builds the joined "66A + 41A + 25A"-style combo columns for one side (Dl/Ul)
// of an NR CA row. Only components that actually participate on that side are
// included; if none do, every field renders as "-".
export function comboSide(components, side) {
  const list = components || []
  const participating = list.filter((c) => c[`bwClass${side}`] != null)

  if (!participating.length) {
    return { combo: DASH, mimo: DASH, mod: DASH, scs: DASH, bw: DASH }
  }

  const combo = participating.map((c) => `${c.band}${c[`bwClass${side}`]}`).join(' + ')
  const mimo = participating.map((c) => fmtScalar(c[`mimo${side}`])).join(' + ')
  const mod = participating.map((c) => fmtMod(c[`modulation${side}`])).join(' + ')
  const scs = participating.map((c) => (c.maxScs != null ? String(c.maxScs) : DASH)).join(' + ')
  const bw = participating.map((c) => fmtScalar(c[`maxBw${side}`])).join(' + ')

  return { combo, mimo, mod, scs, bw }
}

// Sentinel strings used by the backend's compare_devices report — pass through
// verbatim rather than trying to format them as real values.
const REPORT_SENTINELS = new Set(['(not present)', '(bandwidth signature not decoded)'])

// A "bandwidths" diff value is the raw bandwidths array (or a sentinel string
// when one side has no decodable signature at all).
export function fmtBandwidthsFull(value) {
  if (typeof value === 'string') return value
  if (!Array.isArray(value) || !value.length) return DASH
  const lines = value.map((b) => {
    const dl = b.bandwidthsDl && b.bandwidthsDl.length ? b.bandwidthsDl.join(', ') : DASH
    const ul = b.bandwidthsUl && b.bandwidthsUl.length ? b.bandwidthsUl.join(', ') : DASH
    return `${b.scs}kHz DL: ${dl} / UL: ${ul}`
  })
  return lines.join(' | ')
}

// Formats one ref/dut value from a compare_devices "changed" entry, based on
// which field it belongs to. Sentinel strings ("(not present)", etc.) and
// extras.* fields pass through mostly as-is.
export function fmtChangedValue(field, value) {
  if (typeof value === 'string' && REPORT_SENTINELS.has(value)) return value
  if (field === 'bandwidths') return fmtBandwidthsFull(value)
  if (field === 'mimoDl' || field === 'mimoUl') return fmtScalar(value)
  if (field === 'modulationDl' || field === 'modulationUl') return fmtMod(value)
  if (field === 'powerClass') return fmtPowerClass(value)
  if (value == null) return DASH
  if (value === '') return '(empty)'
  if (typeof value === 'object') return JSON.stringify(value)
  return String(value)
}

export { DASH }
