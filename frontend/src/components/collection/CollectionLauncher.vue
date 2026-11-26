<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import {
  createCollectionTask, runFunnelJob,
  type CollectionPeriod, type FunnelJobKind,
} from '../../api/collection'
import { searchSecurities } from '../../api/market'
import { errorMessage } from '../../shared/api/client'
import { collectionTaskName } from '../../shared/utils/collection'
import {
  latestPotentiallyClosedDateIso, shiftDays, todayIsoShanghai,
} from '../../shared/utils/dates'

const emit = defineEmits<{ submitted: []; kind: [DataKind] }>()

type DataKind = 'kline' | 'board' | 'benchmark' | 'financial'
const kind = ref<DataKind>('kline')
watch(kind, value => emit('kind', value))
const busy = ref(false)
const jobResult = ref<Record<string, unknown> | null>(null)
const jobError = ref<string | null>(null)

const defaultDayEnd = latestPotentiallyClosedDateIso()
const end = defaultDayEnd
const form = reactive({
  start_date: shiftDays(end, -30),
  end_date: end,
  mode: 'incremental' as 'full' | 'incremental',
  period: 'day' as CollectionPeriod,
  source_mode: 'tdx_protocol' as 'tdx_protocol' | 'tdx_archive',
  scope: 'all' as 'all' | 'specified',
  securities: [] as string[],
})

const periodOptions: Array<{ value: CollectionPeriod; label: string }> = [
  { value: 'day', label: '日线' },
  { value: 'week', label: '周线' },
  { value: '60min', label: '60 分钟（小时）' },
  { value: '30min', label: '30 分钟' },
  { value: '15min', label: '15 分钟' },
  { value: '5min', label: '5 分钟' },
  { value: '1min', label: '1 分钟' },
]
// 60min (hourly) is part of the automatic schedule; shorter minute periods are manual only.
const intradayPeriods: CollectionPeriod[] = ['60min', '30min', '15min', '5min', '1min']
const manualOnlyPeriods: CollectionPeriod[] = ['30min', '15min', '5min', '1min']
const isIntraday = computed(() => intradayPeriods.includes(form.period))
const isManualOnly = computed(() => manualOnlyPeriods.includes(form.period))
watch(() => form.period, value => {
  if (value !== 'day') form.source_mode = 'tdx_protocol'
  if (intradayPeriods.includes(value)) {
    // The day default is the previous closed day. For intraday periods today's
    // completed bars are valid, so promote only the untouched default.
    if (form.end_date === defaultDayEnd) form.end_date = todayIsoShanghai()
  } else {
    const limit = latestPotentiallyClosedDateIso()
    if (form.end_date > limit) form.end_date = limit
  }
  if (form.start_date > form.end_date) form.start_date = shiftDays(form.end_date, -30)
})

function disabledDate(value: Date): boolean {
  const pad = (part: number) => String(part).padStart(2, '0')
  const iso = `${value.getFullYear()}-${pad(value.getMonth() + 1)}-${pad(value.getDate())}`
  const limit = isIntraday.value
    ? todayIsoShanghai()
    : latestPotentiallyClosedDateIso()
  return iso > limit
}

const securityOptions = ref<Array<{ value: string; label: string }>>([])
const jobDescriptions: Record<Exclude<DataKind, 'kline'>, string> = {
  board: '采集新浪行业/概念板块定义、成员与资金流，写入漏斗板块集合。',
  benchmark: '采集腾讯沪深综合指数近 420 天基准行情，写入漏斗基准集合。',
  financial: '采集 TDX 财务报告并写入漏斗财务集合。',
}
const selectedCount = computed(() => form.securities.length)

async function searchSecurity(query: string): Promise<void> {
  if (!query.trim()) return
  try {
    const payload = await searchSecurities(query.trim(), 20)
    securityOptions.value = payload.securities.map(item => ({
      value: item.security_id, label: `${item.security_id} ${item.name || ''}`.trim(),
    }))
  } catch {
    securityOptions.value = []
  }
}

async function submitKline(): Promise<void> {
  if (!form.start_date || !form.end_date) {
    ElMessage.warning('请选择起止日期。')
    return
  }
  if (form.start_date > form.end_date) {
    ElMessage.warning('开始日期不能晚于结束日期。')
    return
  }
  busy.value = true
  jobError.value = null
  jobResult.value = null
  try {
    if (form.scope === 'specified' && !form.securities.length) {
      ElMessage.warning('请至少选择一只证券，或选择“全部已采集证券”。')
      return
    }
    if (form.scope === 'specified' && form.securities.length > 10000) {
      ElMessage.error('单次最多 10000 只证券。')
      return
    }
    const task = await createCollectionTask({
      start_date: form.start_date,
      end_date: form.end_date,
      mode: form.mode,
      period: form.period,
      scope: form.scope,
      source_mode: form.source_mode,
      ...(form.scope === 'specified' ? { securities: form.securities } : {}),
    })
    ElMessage.success(`采集任务已提交：${collectionTaskName(task)}（排队不代表完成）`)
    emit('submitted')
  } catch (cause) {
    ElMessage.error(errorMessage(cause))
  } finally {
    busy.value = false
  }
}

async function submitJob(): Promise<void> {
  if (kind.value === 'kline') return
  busy.value = true
  jobError.value = null
  jobResult.value = null
  try {
    const result = await runFunnelJob(kind.value as FunnelJobKind)
    jobResult.value = result
    if (result.status === 'completed') {
      ElMessage.success('数据任务已完成。')
      emit('submitted')
    } else {
      ElMessage.warning(`任务返回：${String(result.status ?? 'unknown')}`)
    }
  } catch (cause) {
    jobError.value = errorMessage(cause)
    ElMessage.error(jobError.value)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="launcher">
    <div class="spread">
      <div class="row">
        <span class="eyebrow">数据类型</span>
        <el-radio-group v-model="kind" size="small">
          <el-radio-button value="kline">K 线</el-radio-button>
          <el-radio-button value="board">板块数据</el-radio-button>
          <el-radio-button value="benchmark">基准数据</el-radio-button>
          <el-radio-button value="financial">财务数据</el-radio-button>
        </el-radio-group>
      </div>
      <span class="muted footer-hint">HTTP 202 仅代表排队；结果以任务回执为准。</span>
    </div>

    <template v-if="kind === 'kline'">
      <div class="form-grid">
        <label class="field"><span class="eyebrow">周期</span>
          <el-select v-model="form.period" size="small" style="width: 160px">
            <el-option v-for="item in periodOptions" :key="item.value"
                       :label="item.label" :value="item.value" />
          </el-select></label>
        <label class="field"><span class="eyebrow">开始日期</span>
          <el-date-picker v-model="form.start_date" type="date" value-format="YYYY-MM-DD"
                          :disabled-date="disabledDate" size="small" style="width: 140px" /></label>
        <label class="field"><span class="eyebrow">结束日期</span>
          <el-date-picker v-model="form.end_date" type="date" value-format="YYYY-MM-DD"
                          :disabled-date="disabledDate" size="small" style="width: 140px" /></label>
        <label class="field"><span class="eyebrow">更新方式</span>
          <el-radio-group v-model="form.mode" size="small">
            <el-radio-button value="incremental">增量更新</el-radio-button>
            <el-radio-button value="full">全量覆盖</el-radio-button>
          </el-radio-group></label>
        <label class="field"><span class="eyebrow">数据源</span>
          <el-select v-model="form.source_mode" size="small" style="width: 150px"
                     :disabled="form.period !== 'day'">
            <el-option label="TDX 协议" value="tdx_protocol" />
            <el-option label="TDX 官方日线包（仅日线）" value="tdx_archive" />
          </el-select></label>
      </div>

      <div class="form-grid">
        <label class="field"><span class="eyebrow">证券范围</span>
          <el-radio-group v-model="form.scope" size="small">
            <el-radio-button value="all">全部已采集证券</el-radio-button>
            <el-radio-button value="specified">指定证券</el-radio-button>
          </el-radio-group></label>
        <label class="field grow" v-if="form.scope === 'specified'">
          <span class="eyebrow">证券（可搜索多选，已选 {{ selectedCount }}）</span>
          <el-select v-model="form.securities" multiple filterable remote reserve-keyword
                     :remote-method="searchSecurity" size="small" placeholder="输入代码或名称搜索"
                     style="width: 100%; min-width: 260px">
            <el-option v-for="item in securityOptions" :key="item.value"
                       :label="item.label" :value="item.value" />
          </el-select>
        </label>
        <div class="row form-actions">
          <el-button type="primary" size="small" :loading="busy" @click="submitKline">开始采集</el-button>
        </div>
      </div>

      <p class="muted note">
        <strong>增量更新</strong>只补缺失、不修改旧值；<strong>全量覆盖</strong>会按给定窗口重写该证券的数据并删除窗口内旧行。
        <template v-if="form.mode === 'full'">全量窗口越大、证券越多，耗时越长。</template>
        <span v-if="isManualOnly"> 30/15/5/1 分钟线不会进入自动定时任务，只能在此手动触发；结束日期可选今天，只写入已完成的 K 线。</span>
        <span v-else-if="isIntraday"> 60 分钟（小时）线由自动任务拉取，也可在此手动触发；结束日期可选今天，只写入已完成的 K 线，未完成的一根不会入库。</span>
        <span v-else> 自动定时任务覆盖日线、周线和 60 分钟（小时）线；日线/周线结束日期不能超过最近可能收盘日。</span>
      </p>
    </template>

    <template v-else>
      <div class="job-row">
        <p class="muted job-desc">{{ jobDescriptions[kind] }}</p>
        <el-button type="primary" size="small" :loading="busy" @click="submitJob">立即运行</el-button>
      </div>
      <el-alert v-if="jobResult" :type="jobResult.status === 'completed' ? 'success' : 'warning'"
                :closable="false" show-icon
                :title="`任务状态：${String(jobResult.status ?? 'unknown')}`"
                :description="JSON.stringify(jobResult)" />
      <el-alert v-if="jobError" type="error" :closable="false" show-icon :title="jobError" />
    </template>
  </div>
</template>

<style scoped>
.launcher {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.form-grid {
  display: flex;
  align-items: flex-end;
  gap: 12px;
  flex-wrap: wrap;
}

.field {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.field.grow {
  flex: 1;
  min-width: 260px;
}

.form-actions {
  margin-left: auto;
}

.job-row {
  display: flex;
  align-items: center;
  gap: 14px;
  flex-wrap: wrap;
}

.job-desc {
  margin: 0;
  flex: 1;
  font-size: 12px;
}

.note,
.footer-hint {
  margin: 0;
  font-size: 11px;
  line-height: 1.7;
}

@media (max-width: 720px) {
  .form-actions {
    margin-left: 0;
  }
}
</style>
