import { describe, expect, it } from 'vitest'
import { useDrawerGuard } from '@/composables/useDrawerGuard'
import {
  formatCurrencyAmount,
  formatPercent,
  isSelfApprovalBlocked,
  isValidFiscalPeriod,
  isValidSalvageRate,
  isValidSha256Hex,
  sumAmountsByCurrency,
} from '@/utils/format'

describe('useDrawerGuard race-condition protection & exact Decimal formatters', () => {
  it('ignores stale out-of-order responses when switching drawer targets rapidly', async () => {
    const drawer = useDrawerGuard<{ id: string }>()

    let resolveSlow!: (v: { id: string }) => void
    const slowPromise = new Promise<{ id: string }>((resolve) => {
      resolveSlow = resolve
    })

    const p1 = drawer.openWith(async () => slowPromise)
    const p2 = drawer.openWith(async () => ({ id: 'ASSET-FAST-2' }))

    await p2
    expect(drawer.data.value).toEqual({ id: 'ASSET-FAST-2' })

    resolveSlow({ id: 'ASSET-SLOW-1' })
    await p1
    expect(drawer.data.value).toEqual({ id: 'ASSET-FAST-2' })
  })

  it('discards in-flight response if drawer is closed before completion', async () => {
    const drawer = useDrawerGuard<{ id: string }>()
    let resolveLate!: (v: { id: string }) => void
    const latePromise = new Promise<{ id: string }>((resolve) => {
      resolveLate = resolve
    })

    const p = drawer.openWith(async () => latePromise)
    drawer.close()
    resolveLate({ id: 'LATE-DATA' })
    await p

    expect(drawer.visible.value).toBe(false)
    expect(drawer.data.value).toBeNull()
  })

  it('sums multi-currency Decimal(18, 6) amounts per ISO currency without float drift or mixing', () => {
    const totals = sumAmountsByCurrency([
      { currency: 'CNY', amount: '100000.123456' },
      { currency: 'CNY', amount: '0.876544' },
      { currency: 'USD', amount: '5000.500000' },
      { currency: 'usd', amount: '1250.250000' },
    ])

    expect(totals).toEqual({
      CNY: '100001.000000',
      USD: '6250.750000',
    })
    expect(formatCurrencyAmount('CNY', totals.CNY)).toBe('CNY 100,001.00')
    expect(formatPercent('0.050000')).toBe('5.00%')
  })

  it('validates SoD self-approval blocking, salvage rate bounds, fiscal periods, and SHA-256 hex', () => {
    const uid = '11111111-1111-1111-1111-111111111111'
    const other = '22222222-2222-2222-2222-222222222222'
    expect(isSelfApprovalBlocked(uid, uid, other)).toBe(true)
    expect(isSelfApprovalBlocked(uid, other, uid)).toBe(true)
    expect(isSelfApprovalBlocked(uid, other, other)).toBe(false)

    expect(isValidSalvageRate('0.05')).toBe(true)
    expect(isValidSalvageRate('0')).toBe(true)
    expect(isValidSalvageRate('1.00')).toBe(false)
    expect(isValidFiscalPeriod('2026-12')).toBe(true)
    expect(isValidFiscalPeriod('2026-13')).toBe(false)
    expect(isValidSha256Hex('a'.repeat(64))).toBe(true)
    expect(isValidSha256Hex('a'.repeat(63))).toBe(false)
  })
})
