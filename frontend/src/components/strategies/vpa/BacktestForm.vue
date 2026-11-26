<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import type { VpaBacktestRequest, VpaDefaults } from '../../../api/strategies/vpa'

const props = defineProps<{ defaults?: VpaDefaults | null; disabled?: boolean }>()
const emit = defineEmits<{ submit: [VpaBacktestRequest] }>()

const policy = computed(() => (props.defaults?.policy ?? {}) as Record<string, unknown>)
const costs = computed(() => (policy.value.costs ?? {}) as Record<string, unknown>)
// The admitted costs window comes from the backend policy; the form never widens it locally.
const admitted = computed<string[]>(() => {
  const value = policy.value.stamp_policy_window
  if (!Array.isArray(value)) return []
  const days = value.filter((item): item is string =>
    typeof item === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(item))
  return days.length === 2 ? days : []
})
const windowStart = computed(() => admitted.value[0] ?? '')
const windowEnd = computed(() => admitted.value[1] ?? '')
const formError = ref<string | null>(null)

function text(value: unknown, fallback: string): string {
  return value === null || value === undefined || value === '' ? fallback : String(value)
}

function withinWindow(day: string): string {
  if (day && windowStart.value && day < windowStart.value) return windowStart.value
  if (day && windowEnd.value && day > windowEnd.value) return windowEnd.value
  return day
}

function pad(value: number): string {
  return String(value).padStart(2, '0')
}

const form = reactive<VpaBacktestRequest>({
  trade_start: '',
  initial_cash: '100000',
  maximum_position_fraction: '0.20',
  maximum_holding_sessions: 20,
  costs: {
    commission_rate: '0.0003',
    minimum_commission: '5',
    transfer_rate: '0.00001',
    sell_stamp_rate: '0.0005',
    slippage_bps: '5',
  },
})

watch(policy, value => {
  form.initial_cash = text(value.default_initial_cash, form.initial_cash)
  form.maximum_position_fraction = text(value.default_maximum_position_fraction, form.maximum_position_fraction)
  form.maximum_holding_sessions = Number(value.maximum_holding_sessions) || form.maximum_holding_sessions
  const defaults = (value.costs ?? {}) as Record<string, unknown>
  form.costs = {
    commission_rate: text(defaults.commission_rate, form.costs.commission_rate),
    minimum_commission: text(defaults.minimum_commission, form.costs.minimum_commission),
    transfer_rate: text(defaults.transfer_rate, form.costs.transfer_rate),
    sell_stamp_rate: text(defaults.sell_stamp_rate, form.costs.sell_stamp_rate),
    slippage_bps: text(defaults.slippage_bps, form.costs.slippage_bps),
  }
  form.trade_start = withinWindow(props.defaults?.start_date ?? '')
}, { immediate: true })

watch(() => form.trade_start, () => { formError.value = null })

function disabledDate(day: Date): boolean {
  const value = `${day.getFullYear()}-${pad(day.getMonth() + 1)}-${pad(day.getDate())}`
  return Boolean((windowStart.value && value < windowStart.value)
    || (windowEnd.value && value > windowEnd.value))
}

function submit(): void {
  if (!form.trade_start) {
    formError.value = '请选择交易起始日。'
    return
  }
  if (windowStart.value && form.trade_start < windowStart.value) {
    formError.value = `费用政策仅准入 ${windowStart.value} 起的交易起始日（卖出印花税 0.05%），更早区间需另行准入。`
    return
  }
  if (windowEnd.value && form.trade_start > windowEnd.value) {
    formError.value = `费用政策仅准入 ${windowEnd.value} 及之前的区间，请调整交易起始日。`
    return
  }
  formError.value = null
  emit('submit', {
    ...form,
    maximum_holding_sessions: Number(form.maximum_holding_sessions),
    costs: { ...form.costs },
  })
}
</script>

<template>
  <div class="backtest-form">
    <div class="form-grid">
      <label class="field">
        <span class="eyebrow">交易起始日</span>
        <el-date-picker v-model="form.trade_start" type="date" value-format="YYYY-MM-DD"
                        :disabled-date="disabledDate" size="small" style="width: 140px" />
      </label>
      <label class="field">
        <span class="eyebrow">初始资金</span>
        <el-input v-model="form.initial_cash" size="small" style="width: 130px" />
      </label>
      <label class="field">
        <span class="eyebrow">最大仓位</span>
        <el-input v-model="form.maximum_position_fraction" size="small" style="width: 110px">
          <template #suffix>比例</template>
        </el-input>
      </label>
      <label class="field">
        <span class="eyebrow">最长持有</span>
        <el-input-number v-model="form.maximum_holding_sessions" :min="1" :max="2000"
                         size="small" controls-position="right" style="width: 110px" />
      </label>
    </div>
    <div class="form-grid costs">
      <label class="field"><span class="eyebrow">佣金率</span>
        <el-input v-model="form.costs.commission_rate" size="small" style="width: 110px" /></label>
      <label class="field"><span class="eyebrow">最低佣金</span>
        <el-input v-model="form.costs.minimum_commission" size="small" style="width: 100px" /></label>
      <label class="field"><span class="eyebrow">过户费</span>
        <el-input v-model="form.costs.transfer_rate" size="small" style="width: 110px" /></label>
      <label class="field"><span class="eyebrow">卖出印花税</span>
        <el-input v-model="form.costs.sell_stamp_rate" size="small" style="width: 110px" /></label>
      <label class="field"><span class="eyebrow">滑点(bps)</span>
        <el-input v-model="form.costs.slippage_bps" size="small" style="width: 100px" /></label>
      <el-button type="primary" size="small" :disabled="disabled" @click="submit">提交资金回测</el-button>
    </div>
    <p v-if="windowStart" class="muted note">
      费用政策准入区间：交易起始日 {{ windowStart }} 起、截止日 {{ windowEnd || '—' }} 及之前（卖出印花税 0.05%，自 {{ windowStart }} 起生效）；更早区间需另行准入，未准入区间不生成收益。
    </p>
    <p v-if="formError" class="form-error">{{ formError }}</p>
    <p class="muted note">
      费率为显式研究假设；回测需要逐日上市/ST/停牌/涨跌停/整手证据，缺少时后端返回 <code>unavailable</code>，不生成收益。
    </p>
  </div>
</template>

<style scoped>
.backtest-form {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.form-grid {
  display: flex;
  align-items: flex-end;
  gap: 10px;
  flex-wrap: wrap;
}

.form-grid.costs {
  padding-top: 10px;
  border-top: 1px solid var(--border-color);
}

.field {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.note {
  margin: 0;
  font-size: 11px;
  line-height: 1.7;
}

.form-error {
  margin: 0;
  font-size: 12px;
  line-height: 1.7;
  color: var(--color-up);
}
</style>
