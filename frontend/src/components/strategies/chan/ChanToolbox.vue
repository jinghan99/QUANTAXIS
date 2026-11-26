<script setup lang="ts">
/**
 * 缠论指标工具箱：分组勾选 + 均线预设 + 已选 chips + 恢复默认。
 *
 * 交互与配色对齐 K 线详情页 `KlineChart.vue` 的工具箱，两个页面同一套习惯。
 * 组件只负责"编辑偏好"，请求与绘制仍由页面/图表负责。
 */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import {
  CHAN_MA_OPTIONS, MA_COLORS, MA_PRESETS, presetActive,
  type ChanIndicatorPreferences, type ChanSubKey,
} from './chanIndicatorCatalog'

const props = defineProps<{
  modelValue: ChanIndicatorPreferences
  /** 当前 bar 数，用于标记数据不足的均线周期。 */
  barCount?: number
  /** 可叠加的更高级别（D/W/M），为空则隐藏该组。 */
  overlayOptions?: string[]
}>()

const emit = defineEmits<{ 'update:modelValue': [value: ChanIndicatorPreferences] }>()

const open = ref(false)
const wrap = ref<HTMLDivElement | null>(null)

const prefs = computed(() => props.modelValue)
const overlayOptions = computed(() => props.overlayOptions || [])

const count = computed(() => {
  const p = prefs.value
  const flags = [p.bi, p.xd, p.zs, p.signals, p.fx, p.overlayW, p.overlayM]
  return flags.filter(Boolean).length + p.maPeriods.length + p.subs.length
})

function patch(update: Partial<ChanIndicatorPreferences>): void {
  emit('update:modelValue', { ...prefs.value, ...update })
}

function toggleFlag(key: 'bi' | 'xd' | 'zs' | 'signals' | 'fx' | 'overlayW' | 'overlayM'): void {
  patch({ [key]: !prefs.value[key] } as Partial<ChanIndicatorPreferences>)
}

function toggleMa(period: number): void {
  const has = prefs.value.maPeriods.includes(period)
  const next = has
    ? prefs.value.maPeriods.filter(p => p !== period)
    : [...prefs.value.maPeriods, period].sort((a, b) => a - b)
  patch({ maPeriods: next })
}

function applyPreset(periods: number[]): void {
  patch({ maPeriods: [...periods].sort((a, b) => a - b) })
}

function toggleSub(key: ChanSubKey): void {
  const has = prefs.value.subs.includes(key)
  patch({ subs: has ? prefs.value.subs.filter(s => s !== key) : [...prefs.value.subs, key] })
}

function periodMissing(period: number): boolean {
  return (props.barCount ?? 0) > 0 && (props.barCount ?? 0) < period
}

function closeOnOutside(event: MouseEvent): void {
  if (!open.value) return
  const target = event.target as Node | null
  if (target && wrap.value?.contains(target)) return
  open.value = false
}

function closeOnEscape(event: KeyboardEvent): void {
  if (event.key === 'Escape') open.value = false
}

onMounted(() => {
  document.addEventListener('mousedown', closeOnOutside)
  document.addEventListener('keydown', closeOnEscape)
})
onBeforeUnmount(() => {
  document.removeEventListener('mousedown', closeOnOutside)
  document.removeEventListener('keydown', closeOnEscape)
})
</script>

<template>
  <div ref="wrap" class="chan-toolbox-wrap">
    <button type="button" class="chan-toolbox-trigger" :class="{ active: open }"
            aria-haspopup="dialog" :aria-expanded="open" @click.stop="open = !open">
      <span class="chan-toolbox-icon" aria-hidden="true">▦</span>
      指标工具箱
      <span class="chan-toolbox-count">{{ count }}</span>
    </button>

    <div v-if="open" class="chan-toolbox" role="dialog" aria-label="缠论指标工具箱">
      <div class="chan-toolbox-head">
        <strong>缠论指标工具箱</strong>
        <button type="button" class="chan-toolbox-close" aria-label="关闭" @click="open = false">×</button>
      </div>

      <section class="chan-toolbox-section">
        <div class="chan-toolbox-title">主图叠加 <small>MAIN</small></div>
        <div class="chan-toolbox-row">
          <span class="chan-toolbox-label">均线组</span>
          <div class="chan-preset-row">
            <button v-for="preset in MA_PRESETS" :key="preset.id" type="button"
                    class="chan-preset" :class="{ active: presetActive(prefs.maPeriods, preset) }"
                    :title="`MA${preset.periods.join('/')}`" @click="applyPreset(preset.periods)">
              {{ preset.label }}<small>{{ preset.hint }}</small>
            </button>
          </div>
        </div>
        <div class="chan-toolbox-row">
          <span class="chan-toolbox-label">周期</span>
          <div class="chan-period-row">
            <button v-for="period in CHAN_MA_OPTIONS" :key="period" type="button"
                    class="chan-period"
                    :class="{ active: prefs.maPeriods.includes(period), missing: periodMissing(period) }"
                    :style="prefs.maPeriods.includes(period) ? { borderColor: MA_COLORS[period], color: MA_COLORS[period] } : {}"
                    :title="periodMissing(period) ? `当前 ${barCount} 根，需 ${period} 根` : `MA${period}`"
                    @click="toggleMa(period)">MA{{ period }}</button>
          </div>
        </div>
        <p class="chan-toolbox-hint">数据不足的周期会标灰且不绘制；均线颜色与 K 线详情页一致。</p>
      </section>

      <section class="chan-toolbox-section">
        <div class="chan-toolbox-title">缠论结构 <small>CHAN</small></div>
        <div class="chan-flag-row">
          <button type="button" class="chan-flag" :class="{ active: prefs.bi }" @click="toggleFlag('bi')">笔</button>
          <button type="button" class="chan-flag" :class="{ active: prefs.xd }" @click="toggleFlag('xd')">线段</button>
          <button type="button" class="chan-flag" :class="{ active: prefs.zs }" @click="toggleFlag('zs')">中枢</button>
          <button type="button" class="chan-flag" :class="{ active: prefs.signals }" @click="toggleFlag('signals')">买卖点</button>
          <button type="button" class="chan-flag" :class="{ active: prefs.fx }" @click="toggleFlag('fx')">分型</button>
        </div>
        <p class="chan-toolbox-hint">分型默认关闭：每根 K 线一个箭头，噪声最大。</p>
      </section>

      <section v-if="overlayOptions.length" class="chan-toolbox-section">
        <div class="chan-toolbox-title">高级别中枢叠加 <small>OVERLAY</small></div>
        <div class="chan-flag-row">
          <button v-if="overlayOptions.includes('W')" type="button" class="chan-flag"
                  :class="{ active: prefs.overlayW }" @click="toggleFlag('overlayW')">周线中枢</button>
          <button v-if="overlayOptions.includes('M')" type="button" class="chan-flag"
                  :class="{ active: prefs.overlayM }" @click="toggleFlag('overlayM')">月线中枢</button>
        </div>
        <p class="chan-toolbox-hint">叠加需要额外请求更高级别数据，失败时主图仍正常显示。</p>
      </section>

      <section class="chan-toolbox-section">
        <div class="chan-toolbox-title">副图 <small>SUB</small></div>
        <button type="button" class="chan-indicator-row" :class="{ active: prefs.subs.includes('VOL') }"
                @click="toggleSub('VOL')">
          <span><strong>成交量</strong> <small>VOL</small><em>按涨跌染色</em></span>
          <span class="chan-state">{{ prefs.subs.includes('VOL') ? '已开启' : '关闭' }}</span>
        </button>
        <button type="button" class="chan-indicator-row" :class="{ active: prefs.subs.includes('MACD') }"
                @click="toggleSub('MACD')">
          <span><strong>MACD</strong> <small>MACD(12,26,9)</small><em>DIF / DEA / 柱</em></span>
          <span class="chan-state">{{ prefs.subs.includes('MACD') ? '已开启' : '关闭' }}</span>
        </button>
        <button type="button" class="chan-indicator-row" :class="{ active: prefs.subs.includes('ATR') }"
                @click="toggleSub('ATR')">
          <span><strong>ATR</strong> <small>ATR(14)</small><em>真实波幅均值（价格单位）</em></span>
          <span class="chan-state">{{ prefs.subs.includes('ATR') ? '已开启' : '关闭' }}</span>
        </button>
        <p class="chan-toolbox-hint">每个副图 110px，主图固定 420px 不压缩。</p>
      </section>
    </div>
  </div>
</template>

<style scoped>
.chan-toolbox-wrap { position: relative; display: inline-block; }
.chan-toolbox-trigger {
  display: inline-flex; align-items: center; gap: 6px; padding: 4px 10px;
  border-radius: 6px; border: 1px solid var(--border-subtle, #1f2933);
  background: var(--bg-elevated, #1b2430); color: var(--text-secondary, #c7d1dc);
  font-size: 12px; cursor: pointer;
}
.chan-toolbox-trigger.active, .chan-toolbox-trigger:hover { border-color: var(--primary, #4b8bf5); }
.chan-toolbox-count {
  min-width: 16px; padding: 0 4px; border-radius: 8px; font-size: 11px;
  background: var(--primary, #4b8bf5); color: #fff; text-align: center;
}
.chan-toolbox {
  position: absolute; z-index: 20; top: calc(100% + 6px); left: 0; width: 460px;
  max-height: 70vh; overflow: auto; padding: 10px 12px;
  border-radius: 8px; border: 1px solid var(--border-strong, #2c3a4a);
  background: var(--bg-panel, #111820); box-shadow: 0 8px 24px rgba(0, 0, 0, 0.45);
}
.chan-toolbox-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 6px; }
.chan-toolbox-close { background: none; border: none; color: var(--text-muted); font-size: 16px; cursor: pointer; }
.chan-toolbox-section { padding: 8px 0; border-top: 1px solid var(--border-subtle, #1f2933); }
.chan-toolbox-section:first-of-type { border-top: none; }
.chan-toolbox-title { font-size: 12px; font-weight: 600; margin-bottom: 6px; }
.chan-toolbox-title small { color: var(--text-muted); font-weight: 400; margin-left: 4px; }
.chan-toolbox-row { display: flex; align-items: center; gap: 8px; margin-bottom: 6px; }
.chan-toolbox-label { color: var(--text-muted); font-size: 11px; width: 36px; }
.chan-preset-row, .chan-period-row, .chan-flag-row { display: flex; gap: 6px; flex-wrap: wrap; }
.chan-preset {
  padding: 3px 8px; border-radius: 5px; border: 1px solid var(--border-subtle, #1f2933);
  background: transparent; color: inherit; font-size: 11px; cursor: pointer;
}
.chan-preset small { display: block; color: var(--text-muted); font-size: 10px; }
.chan-preset.active { border-color: var(--primary, #4b8bf5); color: var(--primary, #4b8bf5); }
.chan-period, .chan-flag {
  padding: 3px 8px; border-radius: 5px; border: 1px solid var(--border-subtle, #1f2933);
  background: transparent; color: inherit; font-size: 11px; cursor: pointer;
}
.chan-period.active, .chan-flag.active { border-color: var(--primary, #4b8bf5); color: var(--primary, #4b8bf5); }
.chan-period.missing { opacity: 0.45; }
.chan-indicator-row {
  display: flex; width: 100%; align-items: center; justify-content: space-between;
  padding: 6px 8px; margin-bottom: 4px; border-radius: 6px; cursor: pointer;
  border: 1px solid var(--border-subtle, #1f2933); background: transparent; color: inherit;
  font-size: 12px; text-align: left;
}
.chan-indicator-row.active { border-color: var(--primary, #4b8bf5); }
.chan-indicator-row em { font-style: normal; color: var(--text-muted); margin-left: 6px; font-size: 11px; }
.chan-state { color: var(--text-muted); font-size: 11px; }
.chan-toolbox-hint { margin: 4px 0 0; color: var(--text-muted); font-size: 11px; line-height: 1.5; }
</style>
