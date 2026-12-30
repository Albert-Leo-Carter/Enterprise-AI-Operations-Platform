import { describe, expect, it } from 'vitest'
import { useDrawerGuard } from '@/composables/useDrawerGuard'
import {
  formatCurrencyAmount,
  formatDecimal,
  isSelfApprovalBlocked,
  isValidSha256Hex,
  sumCurrencyMaps,
} from '@/utils/format'

describe('useDrawerGuard race-condition prevention', () => {
  it('ignores stale out-of-order responses and aborts previous signal', async () => {
    const guard = useDrawerGuard<string>()
    let resolveFirst!: (val: string) => void
    let firstAborted = false

    const p1 = guard.openWith(
      (signal) =>
        new Promise<string>((resolve) => {
          signal.addEventListener('abort', () => {
            firstAborted = true
          })
          resolveFirst = resolve
        })
    )

    const p2 = guard.openWith(async () => 'SECOND_EQUIPMENT_DATA')

    await p2
    expect(firstAborted).toBe(true)
    expect(guard.data.value).toBe('SECOND_EQUIPMENT_DATA')

    resolveFirst('STALE_FIRST_EQUIPMENT_DATA')
    await p1

    expect(guard.data.value).toBe('SECOND_EQUIPMENT_DATA')
    expect(guard.loading.value).toBe(false)
  })

  it('ignores in-flight result after drawer is closed', async () => {
    const guard = useDrawerGuard<string>()
    let resolveReq!: (val: string) => void

    const p = guard.openWith(
      () =>
        new Promise<string>((resolve) => {
          resolveReq = resolve
        })
    )

    guard.close()
    resolveReq('LATE_PAYLOAD')
    await p

    expect(guard.visible.value).toBe(false)
    expect(guard.data.value).toBeNull()
  })
})

describe('Decimal multi-currency formatting & security validators', () => {
  it('preserves exact Decimal formatting and aggregates multi-currency without mixing', () => {
    expect(formatDecimal('1234567.890000', 2, 2)).toBe('1,234,567.89')
    expect(formatCurrencyAmount('USD', '1000.125000')).toBe('USD 1,000.125')

    const totals = sumCurrencyMaps([
      { CNY: '100.100000', USD: '50.250000' },
      { CNY: '200.200000', EUR: '10.000000' },
    ])
    expect(totals).toEqual({
      CNY: '300.300000',
      EUR: '10.000000',
      USD: '50.250000',
    })
  })

  it('validates 64-hex SHA-256 and detects SoD self-approval', () => {
    expect(isValidSha256Hex('a'.repeat(64))).toBe(true)
    expect(isValidSha256Hex('z'.repeat(64))).toBe(false)
    expect(isValidSha256Hex('a'.repeat(63))).toBe(false)

    expect(isSelfApprovalBlocked('user-1', 'USER-1')).toBe(true)
    expect(isSelfApprovalBlocked('user-1', 'user-2')).toBe(false)
    expect(isSelfApprovalBlocked('user-1', null)).toBe(false)
  })
})
