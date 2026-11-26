<script setup lang="ts">
import { computed } from 'vue'
import PanelCard from '../../../shared/components/PanelCard.vue'
import StatCard from '../../../shared/components/StatCard.vue'
import LineChart from '../../../shared/components/LineChart.vue'
import StatusTag from '../../../shared/components/StatusTag.vue'
import type { VpaRun } from '../../../api/strategies/vpa'
import { changeClass, formatNumber, formatPercent } from '../../../shared/utils/format'

const props = defineProps<{
  run: VpaRun | null
  trades: Array<Record<string, unknown>>
  events: Array<Record<string, unknown>>
}>()

const result = computed(() => (props.run?.result ?? {}) as Record<string, unknown>)
const metrics = computed(() => (result.value.metrics ?? {}) as Record<string, unknown>)
const errors = computed(() => {
  const fromResult = result.value.errors
  const fromRun = props.run?.errors
  const list = Array.isArray(fromResult) ? fromResult : Array.isArray(fromRun) ? fromRun : []
  return list.map(String)
})
const curve = computed(() => {
  const rows = result.value.equity_curve
  if (!Array.isArray(rows)) return []
  return rows
    .map(row => row as Record<string, unknown>)
    .filter(row => typeof row.date === 'string' && row.equity !== undefined)
    .map(row => ({ time: String(row.date), value: Number(row.equity) }))
})
const tradeColumns = computed(() => {
  const first = props.trades[0]
  if (!first) return []
  return Object.keys(first)
    .filter(key => !['_id', 'details', 'events'].includes(key)
      && (first[key] === null || typeof first[key] !== 'object'))
    .slice(0, 9)
})
const finished = computed(() => props.run && !['queued', 'running', 'saving'].includes(props.run.status))
const effectiveKind = computed(() => String(props.run?.kind ?? props.run?.request?.kind ?? '—'))
const effectiveSecurity = computed(() => String(props.run?.security_id ?? props.run?.request?.security_id ?? '—'))
const effectiveTimeframe = computed(() => (props.run?.timeframe ?? props.run?.request?.timeframe) === '60min' ? '60分钟' : '日线')
const kindText = computed(() => ({ analyze: '分析', replay: '回放', backtest: '回测' } as Record<string, string>)[effectiveKind.value] ?? effectiveKind.value)
const statusText = computed(() => ({
  queued: '已排队', running: '运行中', saving: '保存中', completed: '已完成',
  partial: '部分完成', failed: '失败', cancelled: '已取消', unavailable: '不可用',
} as Record<string, string>)[String(props.run?.status ?? '')] ?? String(props.run?.status ?? ''))

function exportRun(): void {
  if (!props.run) return
  window.open(`/vpa/api/runs/${props.run.run_id}/export`, '_blank', 'noopener')
}
</script>

<template>
  <div v-if="run" class="run-result">
    <div class="spread">
      <div class="row">
        <StatusTag :status="run.status" />
        <span class="mono">{{ run.run_id.slice(0, 8) }}</span>
        <span class="muted">{{ kindText }} · {{ effectiveSecurity }} · {{ effectiveTimeframe }}</span>
        <span class="muted mono">{{ run.processed ?? 0 }} / {{ run.total ?? '—' }}</span>
      </div>
      <div class="row">
        <el-progress :percentage="Math.round(Number(run.progress ?? 0) * 100)" :stroke-width="6"
                     :show-text="false" style="width: 120px" />
        <el-button size="small" :disabled="!finished" @click="exportRun">导出 JSON</el-button>
      </div>
    </div>

    <el-alert v-if="errors.length" type="warning" :closable="false" show-icon
              :title="errors.join('；')" class="run-alert" />

    <template v-if="effectiveKind === 'backtest' && finished">
      <div class="grid grid-4 metrics">
        <StatCard label="总收益" :value="formatPercent(metrics.total_return)"
                  :tone="changeClass(metrics.total_return) === 'up' ? 'up' : 'down'" />
        <StatCard label="最大回撤" :value="formatPercent(metrics.maximum_drawdown)" tone="warning" />
        <StatCard label="平仓次数" :value="formatNumber(metrics.closed_trades, 0)" tone="info"
                  :hint="`胜率 ${metrics.win_rate === null || metrics.win_rate === undefined ? '—' : formatPercent(metrics.win_rate)}`" />
        <StatCard label="手续费" :value="formatNumber(metrics.fees_paid, 2)" hint="含佣金/过户/印花/滑点" />
      </div>

      <div class="panel">
        <div class="panel-head"><h3 class="panel-title">权益曲线</h3></div>
        <div class="panel-body">
          <LineChart :points="curve" :height="220" />
        </div>
      </div>

      <PanelCard title="成交与未成交原因" :subtitle="`${trades.length} 条`" flush
                 :empty="!trades.length" empty-text="本次回测没有成交记录">
        <div class="scroll-x">
          <table class="quant-table">
            <thead>
              <tr><th v-for="column in tradeColumns" :key="column">{{ column }}</th></tr>
            </thead>
            <tbody>
              <tr v-for="(row, index) in trades" :key="index">
                <td v-for="column in tradeColumns" :key="column" class="mono">
                  {{ row[column] === null || row[column] === undefined ? '—' : row[column] }}
                </td>
              </tr>
            </tbody>
          </table>
        </div>
      </PanelCard>

      <p class="muted note">
        研究近似（日线开盘执行），未计基准收益；<span class="mono">{{ String(result.execution_quality ?? '') }}</span>。
        未成交信号：<span class="mono">{{ result.unexecuted_end_signal ? JSON.stringify(result.unexecuted_end_signal) : '无' }}</span>
      </p>
    </template>

    <el-empty v-else-if="finished" :description="`${kindText}运行结束：${statusText}`" :image-size="52" />
    <p v-else class="muted note">运行中，结果将在完成后自动载入。</p>
  </div>
  <el-empty v-else description="提交一次运行后在此查看结果" :image-size="52" />
</template>

<style scoped>
.run-result {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.run-alert {
  margin: 0;
}

.metrics {
  gap: 10px;
}

.note {
  font-size: 11px;
  margin: 0;
  line-height: 1.8;
}
</style>
