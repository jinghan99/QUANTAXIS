import { onBeforeUnmount, ref, shallowRef, type Ref } from 'vue'
import { errorMessage } from '../api/client'

export interface AsyncState<T> {
  data: Ref<T | null>
  error: Ref<string | null>
  loading: Ref<boolean>
  loaded: Ref<boolean>
  run: () => Promise<void>
}

/** Single loader with cancellation-safe reload; every view uses this instead of ad-hoc fetch code. */
export function useAsync<T>(loader: (signal: AbortSignal) => Promise<T>): AsyncState<T> {
  const data = shallowRef<T | null>(null)
  const error = ref<string | null>(null)
  const loading = ref(false)
  const loaded = ref(false)
  let controller: AbortController | null = null

  async function run(): Promise<void> {
    controller?.abort()
    controller = new AbortController()
    loading.value = true
    error.value = null
    try {
      data.value = await loader(controller.signal)
      loaded.value = true
    } catch (cause) {
      if (controller.signal.aborted) return
      error.value = errorMessage(cause)
    } finally {
      if (!controller.signal.aborted) loading.value = false
    }
  }

  onBeforeUnmount(() => controller?.abort())
  return { data, error, loading, loaded, run }
}
