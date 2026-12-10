<script setup lang="ts">
/**
 * 实时报价条：个股或大盘指数，页面可见时按固定间隔刷新（默认 3 秒）。
 *
 * 只展示服务端返回的真实报价；失败时显示"实时报价不可用"，不回退到上一笔价格
 * 冒充最新价。收盘后仍展示最后一笔报价，并用"收盘"标识说明。
 */
import { onMounted, onUnmounted, ref } from 'vue'
import { getQuotes, type QuoteItem, type QuoteResponse } from '../../api/market'
import { errorMessage } from '../../shared/api/client'
import { changeClass, formatCompact, formatNumber, formatPercent } from '../../shared/utils/format'

const props = withDefaults(defineProps<{
  securities?: string[]
  indices?: string[]
  intervalMs?: number
}>(), {
  securities: () => [],
  indices: () => [],
  intervalMs: 3000,
})

const data = ref<QuoteResponse | null>(null)
const error = ref('')
const loading = ref(false)
const refreshedAt = ref('')
let timer: ReturnType<typeof setInterval> | null = null

async function load(): Promise<void> {
  if (!props.securities.length && !props.indices.length) return
  loading.value = true
  try {
    data.value = await getQuotes({ securities: props.securities, indices: props.indices })
    error.value = ''
    refreshedAt.value = new Date().toLocaleTimeString('zh-CN', { hour12: false })
  } catch (cause) {
    error.value = errorMessage(cause)
  } finally {
    loading.value = false
  }
}

function label(item: QuoteItem): string {
  return item.name || item.security_id
}

function pct(item: QuoteItem): string {
  return item.change_pct === null ? '—' : formatPercent(item.change_pct / 100)
}

function tone(item: QuoteItem): string {
  const cls = changeClass(item.change_pct)
  return cls === 'up' ? 'up' : cls === 'down' ? 'down' : ''
}

onMounted(() => {
  void load()
  timer = setInterval(() => {
    if (document.visibilityState === 'visible') void load()
  }, props.intervalMs)
})

onUnmounted(() => {
  if (timer) clearInterval(timer)
  timer = null
})
</script>

<template>
  <div v-if="securities.length || indices.length" class="live-strip">
    <div class="live-head">
      <span class="eyebrow">实时报价</span>
      <span class="muted mono" v-if="data">
        {{ data.source }} · {{ data.session === 'open' ? '交易中' : '已收盘' }} ·
        {{ refreshedAt || '—' }}
      </span>
      <span class="muted" v-if="loading">刷新中…</span>
    </div>
    <div v-if="error" class="live-error">
      实时报价不可用：{{ error }}
      <span class="muted">（不展示旧价格冒充实时）</span>
    </div>
    <div v-else class="live-items">
      <div v-for="item in data?.items ?? []" :key="item.security_id" class="live-item">
        <div class="live-name">
          <span>{{ label(item) }}</span>
          <span class="muted mono">{{ item.security_id }}</span>
        </div>
        <div class="live-price mono" :class="tone(item)">
          {{ formatNumber(item.price, 2) }}
          <span class="live-pct">{{ pct(item) }}</span>
        </div>
        <div class="muted mono live-meta">
          高 {{ formatNumber(item.high, 2) }} · 低 {{ formatNumber(item.low, 2) }} ·
          额 {{ formatCompact(item.amount) }} · {{ item.time || '—' }}
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.live-strip {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 10px 12px;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  background: var(--color-panel);
}
.live-head {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.live-error {
  color: var(--color-down);
  font-size: 13px;
}
.live-items {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
  gap: 10px;
}
.live-item {
  display: flex;
  flex-direction: column;
  gap: 2px;
}
.live-name {
  display: flex;
  align-items: baseline;
  gap: 6px;
  font-size: 13px;
}
.live-price {
  font-size: 18px;
  font-weight: 600;
}
.live-pct {
  font-size: 13px;
  margin-left: 6px;
}
.live-meta {
  font-size: 11px;
}
</style>
