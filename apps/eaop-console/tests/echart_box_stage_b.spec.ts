import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { nextTick } from 'vue'
import EChartBox from '@/components/EChartBox.vue'

const mockSetOption = vi.fn()
const mockResize = vi.fn()
const mockDispose = vi.fn()
const mockGetDom = vi.fn()
const mockInit = vi.fn()

vi.mock('echarts', () => ({
  init: (...args: unknown[]) => mockInit(...args),
  registerTheme: vi.fn(),
}))

class FakeResizeObserver {
  static instances: FakeResizeObserver[] = []
  callback: ResizeObserverCallback
  disconnected = false

  constructor(callback: ResizeObserverCallback) {
    this.callback = callback
    FakeResizeObserver.instances.push(this)
  }

  observe(): void {}
  unobserve(): void {}
  disconnect(): void {
    this.disconnected = true
  }

  trigger(width: number, height: number): void {
    this.callback([{ contentRect: { width, height } } as ResizeObserverEntry], this as unknown as ResizeObserver)
  }
}

describe('EChartBox Stage B lifecycle & option synchronization', () => {
  let rafQueue: FrameRequestCallback[] = []
  let rafSeq = 0

  beforeEach(() => {
    vi.clearAllMocks()
    FakeResizeObserver.instances = []
    rafQueue = []
    rafSeq = 0

    mockInit.mockImplementation((el: HTMLDivElement) => {
      mockGetDom.mockReturnValue(el)
      return {
        setOption: mockSetOption,
        resize: mockResize,
        dispose: mockDispose,
        getDom: mockGetDom,
      }
    })

    vi.stubGlobal('ResizeObserver', FakeResizeObserver)
    vi.stubGlobal('requestAnimationFrame', (cb: FrameRequestCallback) => {
      rafSeq += 1
      rafQueue.push(cb)
      return rafSeq
    })
    vi.stubGlobal('cancelAnimationFrame', () => {
      rafQueue = []
    })

    Object.defineProperty(HTMLDivElement.prototype, 'clientWidth', { configurable: true, value: 400 })
    Object.defineProperty(HTMLDivElement.prototype, 'clientHeight', { configurable: true, value: 240 })
  })

  afterEach(() => {
    vi.unstubAllGlobals()
  })

  function flushRaf(): void {
    const callbacks = [...rafQueue]
    rafQueue = []
    for (const cb of callbacks) {
      cb(16)
    }
  }

  it('merges pendingSetOption when a ResizeObserver callback fires before RAF flushes', async () => {
    const wrapper = mount(EChartBox, {
      attachTo: document.body,
      props: { option: { series: [{ type: 'line', data: [1, 2] }] } },
    })
    await nextTick()
    flushRaf()
    expect(mockInit).toHaveBeenCalledTimes(1)
    expect(mockSetOption).toHaveBeenCalledTimes(1)

    // Update option (queues forceSetOption=true) and trigger resize (queues forceSetOption=false) BEFORE RAF runs
    await wrapper.setProps({ option: { series: [{ type: 'line', data: [3, 4] }] } })
    await nextTick()
    const obs = FakeResizeObserver.instances[FakeResizeObserver.instances.length - 1]
    obs.trigger(420, 240)

    flushRaf()
    // setOption MUST NOT be dropped by the subsequent resize scheduleSync(false)
    expect(mockSetOption).toHaveBeenCalledTimes(2)
    wrapper.unmount()
  })

  it('disposes existing chart instance when option transitions to null', async () => {
    const wrapper = mount(EChartBox, {
      attachTo: document.body,
      props: { option: { series: [{ type: 'bar', data: [10] }] } },
    })
    await nextTick()
    flushRaf()
    expect(mockInit).toHaveBeenCalledTimes(1)

    await wrapper.setProps({ option: null })
    await nextTick()
    expect(mockDispose).toHaveBeenCalledTimes(1)
    wrapper.unmount()
  })

  it('does not initialize or observe after unmount during pending nextTick', async () => {
    const wrapper = mount(EChartBox, {
      attachTo: document.body,
      props: { option: { series: [{ type: 'line', data: [1] }] }, empty: true },
    })
    await wrapper.setProps({ empty: false })
    wrapper.unmount()
    await nextTick()
    flushRaf()
    expect(mockInit).not.toHaveBeenCalled()
  })
})
