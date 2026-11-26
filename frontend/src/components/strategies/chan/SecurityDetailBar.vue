<script setup lang="ts">
/**
 * 个股详情条：主图上方的一行信息，不占用主图高度、不单独占卡片。
 *
 * 只展示库中真实字段：名称/代码、最新价与涨跌幅、成交量、结构计数、
 * 最近买卖点、持仓。`stock_list` 无行业/市值，故不展示。
 */
import { computed } from 'vue'
import type { ChanChart } from '../../../api/strategies/chan'
import { formatNumber, formatPrice } from '../../../shared/utils/format'

const props = withDefaults(defineProps<{
  chart: ChanChart | null
  security: string
  name?: string
  levelLabel?: string
  watched?: boolean
  holding?: { quantity?: number; float_profit?: number } | null
  refreshing?: boolean
}>(), {
  name: '', levelLabel: '', watched: false, holding: null, refreshing: false,
})

const emit = defineEmits<{ 'toggle-watch': []; refresh: [] }>()

const bars = computed(() => props.chart?.bars ?? [])
const last = computed(() => (bars.value.length ? bars.value[bars.value.length - 1] : null))
const prev = computed(() => (bars.value.length > 1 ? bars.value[bars.value.length - 2] : null))
const change = computed(() => {
  if (!last.value || !prev.value || !prev.value.close) return null
  return last.value.close / prev.value.close - 1
})
const latestSignal = computed(() => {
  const signals = props.chart?.signals ?? []
  return signals.length ? signals[signals.length - 1] : null
})
const tone = computed(() => (change.value === null ? '' : change.value >= 0 ? 'up' : 'down'))
</script>

<template>
  <div class="detail-bar">
    <span class="identity">
      <span class="name">{{ name || '名称未采集' }}</span>
      <span class="code mono">{{ security }}</span>
      <el-tag v-if="watched" size="small" type="info">自选</el-tag>
      <span v-if="levelLabel" class="muted">{{ levelLabel }}</span>
    </span>

    <span class="price">
      <span class="mono big" :class="tone">{{ last ? formatPrice(last.close) : '—' }}</span>
      <span class="mono" :class="tone">
        {{ change === null ? '—' : `${(change * 100).toFixed(2)}%` }}
      </span>
      <span class="muted">{{ last ? last.dt.slice(0, 10) : '—' }}</span>
    </span>

    <span class="stat"><span class="muted">量</span><span class="mono">{{ last ? formatNumber(last.vol, 0) : '—' }}</span></span>
    <span class="stat"><span class="muted">笔/段/中枢</span>
      <span class="mono">{{ chart ? `${chart.bi.length}/${chart.xd.length}/${chart.zs.length}` : '—' }}</span>
    </span>
    <span class="stat"><span class="muted">最近信号</span>
      <span class="mono">{{ latestSignal ? `${latestSignal.type} ${latestSignal.dt.slice(5, 10)}` : '—' }}</span>
    </span>
    <span class="stat"><span class="muted">持仓</span>
      <span class="mono">{{ holding?.quantity ? `${formatNumber(holding.quantity, 0)} 股` : '无' }}</span>
    </span>
    <span class="stat"><span class="muted">盈亏</span>
      <span class="mono" :class="(holding?.float_profit ?? 0) >= 0 ? 'up' : 'down'">
        {{ holding?.float_profit == null ? '—' : formatNumber(holding.float_profit, 2) }}
      </span>
    </span>

    <span class="actions">
      <el-button size="small" :loading="refreshing" @click="emit('refresh')">刷新行情</el-button>
      <el-button size="small" :type="watched ? 'default' : 'primary'" plain @click="emit('toggle-watch')">
        {{ watched ? '移出自选' : '加自选' }}
      </el-button>
    </span>
  </div>
</template>

<style scoped>
.detail-bar {
  display: flex; align-items: center; gap: 14px; flex-wrap: wrap;
  padding: 6px 10px; margin-bottom: 8px; border-radius: 6px;
  background: var(--bg-elevated, #1b2430);
  border: 1px solid var(--border-subtle, #1f2933);
  font-size: 12px;
}
.identity { display: inline-flex; align-items: center; gap: 8px; }
.name { font-size: 14px; font-weight: 600; }
.code { color: var(--text-muted); }
.price { display: inline-flex; align-items: baseline; gap: 8px; }
.big { font-size: 18px; font-weight: 600; }
.stat { display: inline-flex; align-items: baseline; gap: 4px; }
.actions { display: inline-flex; gap: 6px; margin-left: auto; }
.muted { color: var(--text-muted); }
.up { color: var(--up, #e05252); }
.down { color: var(--down, #3aa76d); }
</style>
