import { describe, expect, it } from 'vitest'
import { useDrawerGuard } from '@/composables/useDrawerGuard'
import {
  compareDecimalStrings,
  formatCurrencyAmount,
  formatDecimal,
  isSelfApprovalBlocked,
  isValidDecimalInput,
  isValidSha256Hex,
} from '@/utils/format'

describe('useDrawerGuard race-condition protection', () => {
  it('ignores out-of-order stale response when a newer drawer open finishes first', async () => {
    const drawer = useDrawerGuard<string>()

    let resolveFirst!: (val: string) => void
    const firstPromise = drawer.openWith(
      () =>
        new Promise<string>((resolve) => {
          resolveFirst = resolve
        })
    )

    const secondPromise = drawer.openWith(async () => 'SECOND_FRESH_DATA')
    await secondPromise
    expect(drawer.data.value).toBe('SECOND_FRESH_DATA')

    resolveFirst('FIRST_STALE_DATA')
    await firstPromise

    expect(drawer.data.value).toBe('SECOND_FRESH_DATA')
    expect(drawer.loading.value).toBe(false)
  })

  it('ignores response arriving after drawer is closed', async () => {
    const drawer = useDrawerGuard<string>()
    let resolveReq!: (val: string) => void
    const pending = drawer.openWith(
      () =>
        new Promise<string>((resolve) => {
          resolveReq = resolve
        })
    )
    drawer.close()
    resolveReq('LATE_DATA')
    await pending

    expect(drawer.visible.value).toBe(false)
    expect(drawer.data.value).toBeNull()
  })
})

describe('FinanceX Decimal & compliance formatters', () => {
  it('formats Decimal strings without float precision loss', () => {
    expect(formatDecimal('123456789012.345600', 4, 2)).toBe('123,456,789,012.3456')
    expect(formatCurrencyAmount('USD', '500000.000000')).toBe('USD 500,000.00')
    expect(compareDecimalStrings('100.000001', '100.000000')).toBe(1)
    expect(compareDecimalStrings('50.00', '50.000000')).toBe(0)
    expect(isValidDecimalInput('999.123456')).toBe(true)
    expect(isValidDecimalInput('0')).toBe(false)
    expect(isValidDecimalInput('-10')).toBe(false)
  })

  it('validates SHA-256 hex digest and SoD self-approval check', () => {
    const validSha = 'a'.repeat(64)
    expect(isValidSha256Hex(validSha)).toBe(true)
    expect(isValidSha256Hex('abc123')).toBe(false)
    expect(isValidSha256Hex('g'.repeat(64))).toBe(false)

    expect(isSelfApprovalBlocked('user-001', 'USER-001')).toBe(true)
    expect(isSelfApprovalBlocked('user-001', 'user-002')).toBe(false)
    expect(isSelfApprovalBlocked('user-001', null)).toBe(false)
  })
})
