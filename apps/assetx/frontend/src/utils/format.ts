/**
 * Format exact backend Decimal(18, 6) string without float precision loss.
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

export function formatCurrencyAmount(
  currency: string,
  raw: string | number | null | undefined,
  maxDecimals = 2
): string {
  const ccy = (currency || '').trim().toUpperCase()
  const formatted = formatDecimal(raw, maxDecimals, 2)
  return ccy ? `${ccy} ${formatted}` : formatted
}

export function formatPercent(rateRaw: string | number | null | undefined): string {
  if (rateRaw === null || rateRaw === undefined || rateRaw === '') return '—'
  const scaled = toScaledBigInt(rateRaw)
  // rate * 100 with 2 decimal places -> divide scaled (1e6) by 1e2 => 1e4
  const pctScaled = scaled * 100n
  const sign = pctScaled < 0n ? '-' : ''
  const absVal = pctScaled < 0n ? -pctScaled : pctScaled
  const rawStr = absVal.toString().padStart(7, '0')
  const intPart = rawStr.slice(0, -6)
  const fracPart = rawStr.slice(-6, -4)
  return `${sign}${intPart}.${fracPart}%`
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
 * Group and sum exact Decimal(18, 6) strings per ISO currency without float arithmetic
 * or cross-currency mixing (strictly respects ASSETX_CURRENCY_MISMATCH semantics).
 */
export function sumAmountsByCurrency(
  items: Array<{ currency: string; amount: string | number }>
): Record<string, string> {
  const acc = new Map<string, bigint>()
  for (const item of items) {
    const ccy = (item.currency || '').trim().toUpperCase()
    if (!ccy) continue
    const scaled = toScaledBigInt(item.amount)
    acc.set(ccy, (acc.get(ccy) ?? 0n) + scaled)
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

export function isValidSalvageRate(raw: string): boolean {
  return (
    /^\d+(?:\.\d{1,6})?$/.test(raw.trim()) &&
    compareDecimalStrings(raw, '0') >= 0 &&
    compareDecimalStrings(raw, '1') < 0
  )
}

export function isValidFiscalPeriod(raw: string): boolean {
  return /^\d{4}-(0[1-9]|1[0-2])$/.test(raw.trim())
}

export function isValidSha256Hex(raw: string): boolean {
  return /^[a-fA-F0-9]{64}$/.test(raw.trim())
}

export function isSelfApprovalBlocked(
  currentUserId: string | null | undefined,
  createdBy: string | null | undefined,
  submittedBy?: string | null | undefined
): boolean {
  if (!currentUserId) return false
  const actor = currentUserId.trim().toLowerCase()
  if (createdBy && createdBy.trim().toLowerCase() === actor) return true
  if (submittedBy && submittedBy.trim().toLowerCase() === actor) return true
  return false
}

export function createIdempotencyKey(prefix = 'assetx'): string {
  if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
    return `${prefix}-${crypto.randomUUID()}`
  }
  return `${prefix}-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`
}

export function currentFiscalPeriod(): string {
  const now = new Date()
  const y = now.getFullYear()
  const m = String(now.getMonth() + 1).padStart(2, '0')
  return `${y}-${m}`
}
