import { describe, expect, it } from 'vitest'
import { useDrawerGuard } from '@/composables/useDrawerGuard'
import {
  ALLOWED_SUPPLIER_TRANSITIONS,
  compareDecimalStrings,
  formatCurrencyAmount,
  formatDecimal,
  subtractDecimalStrings,
} from '@/utils/format'

describe('Drawer Race-Condition Guard & Decimal Formatting Utilities', () => {
  it('ignores stale out-of-order drawer responses when switching items rapidly', async () => {
    const drawer = useDrawerGuard<{ id: string }>()

    let resolveFirst!: (val: { id: string }) => void
    let resolveSecond!: (val: { id: string }) => void

    const p1 = drawer.openWith(
      () =>
        new Promise<{ id: string }>((resolve) => {
          resolveFirst = resolve
        })
    )
    const p2 = drawer.openWith(
      () =>
        new Promise<{ id: string }>((resolve) => {
          resolveSecond = resolve
        })
    )

    // Second request resolves first
    resolveSecond({ id: 'ITEM-2' })
    await p2
    expect(drawer.data.value).toEqual({ id: 'ITEM-2' })

    // First (stale) request resolves later — MUST NOT overwrite ITEM-2
    resolveFirst({ id: 'ITEM-1-STALE' })
    await p1
    expect(drawer.data.value).toEqual({ id: 'ITEM-2' })
  })

  it('aborts in-flight drawer load and clears state on close()', async () => {
    const drawer = useDrawerGuard<string>()
    let aborted = false

    const p = drawer.openWith(
      (signal) =>
        new Promise<string>((resolve) => {
          signal.addEventListener('abort', () => {
            aborted = true
          })
          setTimeout(() => resolve('LATE-DATA'), 50)
        })
    )

    drawer.close()
    await p
    expect(aborted).toBe(true)
    expect(drawer.visible.value).toBe(false)
    expect(drawer.data.value).toBeNull()
  })

  it('formats exact Decimal strings without float precision drift', () => {
    expect(formatDecimal('123456789012.123456', 6, 2)).toBe('123,456,789,012.123456')
    expect(formatCurrencyAmount('USD', '10000.500000')).toBe('USD 10,000.50')
    expect(compareDecimalStrings('10.000001', '10.000000')).toBe(1)
    expect(subtractDecimalStrings('100.000000', '35.250000')).toBe('64.750000')
  })

  it('enforces supplier state machine blocking BLACKLISTED/DEACTIVATED return to ACTIVE', () => {
    expect(ALLOWED_SUPPLIER_TRANSITIONS.BLACKLISTED).toEqual(['DEACTIVATED'])
    expect(ALLOWED_SUPPLIER_TRANSITIONS.DEACTIVATED).toEqual([])
    expect(ALLOWED_SUPPLIER_TRANSITIONS.BLACKLISTED.includes('ACTIVE')).toBe(false)
  })
})
