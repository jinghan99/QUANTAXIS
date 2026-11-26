<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { AreaSeries, ColorType, CrosshairMode, createChart, type IChartApi, type ISeriesApi } from 'lightweight-charts'

export interface LinePoint { time: string; value: number }

const props = withDefaults(defineProps<{
  points: LinePoint[]
  height?: number
  tone?: 'primary' | 'up' | 'down'
  zeroLine?: boolean
}>(), { height: 220, tone: 'primary', zeroLine: false })

const container = ref<HTMLDivElement | null>(null)
let chart: IChartApi | null = null
let series: ISeriesApi<'Area'> | null = null

function css(name: string, fallback: string): string {
  if (typeof document === 'undefined') return fallback
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback
}

function color(): string {
  if (props.tone === 'up') return css('--color-up', '#ff3d71')
  if (props.tone === 'down') return css('--color-down', '#00e676')
  return css('--color-primary', '#2979ff')
}

function render(): void {
  if (!series) return
  const line = color()
  series.applyOptions({
    lineColor: line,
    topColor: `${line}55`,
    bottomColor: `${line}05`,
  })
  series.setData(props.points.map(point => ({ time: point.time, value: point.value })))
  chart?.timeScale().fitContent()
}

onMounted(() => {
  if (!container.value) return
  chart = createChart(container.value, {
    autoSize: true,
    height: props.height,
    layout: {
      background: { type: ColorType.Solid, color: 'transparent' },
      textColor: css('--text-muted', '#64748b'),
      fontFamily: css('--font-mono', 'monospace'),
      fontSize: 10,
      attributionLogo: false,
    },
    grid: {
      vertLines: { color: 'rgba(45,58,79,0.3)' },
      horzLines: { color: 'rgba(45,58,79,0.3)' },
    },
    rightPriceScale: { borderColor: css('--border-color', '#2d3a4f') },
    timeScale: { borderColor: css('--border-color', '#2d3a4f'), timeVisible: false },
    crosshair: { mode: CrosshairMode.Normal },
  })
  series = chart.addSeries(AreaSeries, {
    priceLineVisible: false,
    lastValueVisible: true,
    lineWidth: 2,
  })
  render()
})

watch(() => props.points, render, { deep: false })

onBeforeUnmount(() => {
  chart?.remove()
  chart = null
  series = null
})
</script>

<template>
  <div class="line-wrap" :style="{ height: `${height}px` }">
    <div ref="container" class="line-chart" />
    <div v-if="!points.length" class="line-empty muted">暂无数据</div>
  </div>
</template>

<style scoped>
.line-wrap {
  position: relative;
  width: 100%;
  min-width: 0;
}

.line-chart {
  width: 100%;
  height: 100%;
}

.line-empty {
  position: absolute;
  inset: 0;
  display: grid;
  place-items: center;
  font-size: 12px;
  pointer-events: none;
}
</style>
