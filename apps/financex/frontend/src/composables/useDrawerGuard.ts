import { getCurrentInstance, onBeforeUnmount, ref } from 'vue'

/**
 * Race-condition guard for asynchronous detail drawers.
 * Cancels previous in-flight requests via AbortController and ignores any
 * out-of-order responses using a monotonically increasing request token.
 */
export function useDrawerGuard<T>() {
  const visible = ref(false)
  const loading = ref(false)
  const data = ref<T | null>(null)
  const errorMessage = ref<string | null>(null)

  let seq = 0
  let controller: AbortController | null = null

  function abortInflight(): void {
    if (controller) {
      controller.abort()
      controller = null
    }
  }

  async function openWith(
    loader: (signal: AbortSignal) => Promise<T>,
    onErrorMessage?: (err: unknown) => string
  ): Promise<T | null> {
    abortInflight()
    const currentSeq = ++seq
    controller = new AbortController()
    visible.value = true
    loading.value = true
    errorMessage.value = null
    data.value = null

    try {
      const result = await loader(controller.signal)
      if (currentSeq !== seq || !visible.value) {
        return null
      }
      data.value = result
      return result
    } catch (err: unknown) {
      if (currentSeq !== seq || !visible.value) {
        return null
      }
      if (err instanceof Error && (err.name === 'CanceledError' || err.name === 'AbortError')) {
        return null
      }
      errorMessage.value = onErrorMessage ? onErrorMessage(err) : '加载详情失败'
      return null
    } finally {
      if (currentSeq === seq) {
        loading.value = false
      }
    }
  }

  function close(): void {
    seq += 1
    abortInflight()
    visible.value = false
    loading.value = false
    data.value = null
    errorMessage.value = null
  }

  if (getCurrentInstance()) {
    onBeforeUnmount(() => {
      abortInflight()
    })
  }

  return {
    visible,
    loading,
    data,
    errorMessage,
    openWith,
    close,
  }
}
