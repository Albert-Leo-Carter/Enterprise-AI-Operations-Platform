/**
 * Format exact backend Decimal string without float precision loss.
 * Preserves sign and inserts thousand separators on the integer part.
 */
export function formatDecimal(raw: string | number | null | undefined, maxDecimals = 2, minDecimals = 2): string {
  if (raw === null || raw === undefined || raw === '') return '—'
  const str = String(raw).trim()
  const match = str.match(/^(-?)(\d+)(?:\.(\d+))?$/)
  if (!match) return str
  const sign = match[1]
  const intPart = match[2].replace(/\B(?=(\d{3})+(?!\d))/g, ',')
  const fracRaw = match[3] || ''
  if (maxDecimals <= 0) {
    return `${sign}${intPart}`
  }
  const trimmed = fracRaw.replace(/0+$/, '')
  const targetLen = Math.max(minDecimals, Math.min(maxDecimals, trimmed.length))
  const frac = fracRaw.padEnd(targetLen, '0').slice(0, targetLen)
  return frac.length > 0 ? `${sign}${intPart}.${frac}` : `${sign}${intPart}`
}

export function formatCurrencyAmount(currency: string, raw: string | number | null | undefined): string {
  const ccy = (currency || '').trim().toUpperCase()
  const formatted = formatDecimal(raw, 4, 2)
  return ccy ? `${ccy} ${formatted}` : formatted
}

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return '—'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  return d.toLocaleString('zh-CN', { hour12: false })
}

function toScaledBigInt(val: string | number): bigint {
  const str = String(val).trim()
  const match = str.match(/^(-?)(\d+)(?:\.(\d+))?$/)
  if (!match) return 0n
  const sign = match[1] === '-' ? -1n : 1n
  const intPart = match[2]
  const fracPart = (match[3] || '').padEnd(6, '0').slice(0, 6)
  return sign * BigInt(intPart + fracPart)
}

export function compareDecimalStrings(a: string | number, b: string | number): number {
  const ba = toScaledBigInt(a)
  const bb = toScaledBigInt(b)
  if (ba > bb) return 1
  if (ba < bb) return -1
  return 0
}

/**
 * Sum exact Decimal strings per currency without float arithmetic or cross-currency mixing.
 */
export function sumCurrencyMaps(maps: Array<Record<string, string>>): Record<string, string> {
  const acc = new Map<string, bigint>()
  for (const m of maps) {
    for (const [rawCcy, rawAmt] of Object.entries(m || {})) {
      const ccy = rawCcy.trim().toUpperCase()
      if (!ccy) continue
      const scaled = toScaledBigInt(rawAmt)
      acc.set(ccy, (acc.get(ccy) ?? 0n) + scaled)
    }
  }
  const out: Record<string, string> = {}
  const sortedKeys = Array.from(acc.keys()).sort()
  for (const ccy of sortedKeys) {
    const val = acc.get(ccy) ?? 0n
    const sign = val < 0n ? '-' : ''
    const absVal = val < 0n ? -val : val
    const rawStr = absVal.toString().padStart(7, '0')
    const intPart = rawStr.slice(0, -6)
    const fracPart = rawStr.slice(-6)
    out[ccy] = `${sign}${intPart}.${fracPart}`
  }
  return out
}

export function isValidPositiveDecimalInput(raw: string): boolean {
  return /^\d+(?:\.\d{1,6})?$/.test(raw.trim()) && compareDecimalStrings(raw, '0') > 0
}

export function isValidNonNegativeDecimalInput(raw: string): boolean {
  return /^\d+(?:\.\d{1,6})?$/.test(raw.trim())
}

export function isValidSignedDecimalInput(raw: string): boolean {
  return /^-?\d+(?:\.\d{1,6})?$/.test(raw.trim())
}

export function isValidSha256Hex(raw: string): boolean {
  return /^[a-fA-F0-9]{64}$/.test(raw.trim())
}

export function isSelfApprovalBlocked(
  currentUserId: string | null | undefined,
  creatorOrSubmitterId: string | null | undefined
): boolean {
  if (!currentUserId || !creatorOrSubmitterId) return false
  return currentUserId.trim().toLowerCase() === creatorOrSubmitterId.trim().toLowerCase()
}

export function createIdempotencyKey(prefix = 'indx'): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return `${prefix}-${crypto.randomUUID()}`
  }
  return `${prefix}-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`
}
