<script setup lang="ts">
/**
 * 沪市 B2 上涨概率榜：只读展示 + 触发后台刷新。
 *
 * 口径：沪市 A 股（默认排除 ST/退）→ 最近 window 根内确认过 B2 → 完整 ChanVPA →
 * 按该池历史 B2 的 horizon 日上涨概率排序。概率为历史频率，不是交易指令。
 */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import PanelCard from '../../../shared/components/PanelCard.vue'
import StateBlock from '../../../shared/components/StateBlock.vue'
import SecurityTag from '../../../shared/components/SecurityTag.vue'
import { errorMessage } from '../../../shared/api/client'
import { formatNumber, formatRatioPercent } from '../../../shared/utils/format'
import {
  getChanVpaRank, refreshChanVpaRank,
  type ChanVpaRank,
} from '../../../api/strategies/chanvpa'

const props = withDefaults(defineProps<{
  fetcher?: (() => Promise<ChanVpaRank>) | null
  refresher?: (() => Promise<ChanVpaRank>) | null
  pollMs?: number
}>(), { fetcher: null, refresher: null, pollMs: 5000 })

const emit = defineEmits<{ select: [securityId: string] }>()

const rank = ref<ChanVpaRank | null>(null)
const ranking = ref<'b2_probability' | 'composite'>('b2_probability')
const loading = ref(false)
const refreshing = ref(false)
const error = ref<string | null>(null)
let timer: number | null = null

const horizon = computed(() => rank.value?.request?.horizon ?? 5)
const windowBars = computed(() => rank.value?.request?.window ?? 10)
const warming = computed(() => rank.value?.status === 'warming')
const percent = computed(() => {
  const total = rank.value?.total ?? 0
  const done = rank.value?.done ?? 0
  if (!total) return 0
  return Math.min(100, Math.round((done / total) * 100))
})
const phaseText = computed(() => {
  const phase = rank.value?.phase
  if (phase === 'prefilter') return '预筛结构'
  if (phase === 'analyze') return '完整分析'
  return '排队中'
})
const subtitle = computed(() => {
  if (!rank.value?.as_of) return '沪市 A 股 · 仅 B2'
  return `as_of ${rank.value.as_of} · 仅 B2 · ${horizon.value} 日`
})
const coverage = computed(() => rank.value?.coverage ?? null)
const emptyReason = computed(() => {
  if (rank.value?.status === 'failed') return rank.value.reason || '扫描失败'
  if (!rank.value?.coverage?.candidates) return '最近窗口内没有确认的 B2'
  return error.value || '暂无可排序的 B2'
})
const basisLabels: Record<string, string> = {
  stock_shrunk: '个股收缩',
  full_bucket: '同结构桶',
  signal_type: '同类型',
  base_rate: '池基准',
  insufficient_samples: '样本不足',
  pooled_conditional_frequency: '池化条件频率',
}

function stopPolling(): void {
  if (timer !== null) {
    window.clearInterval(timer)
    timer = null
  }
}

function startPolling(): void {
  if (timer !== null || !props.pollMs || props.pollMs <= 0) return
  timer = window.setInterval(() => { void load() }, props.pollMs)
}

async function apply(promise: Promise<ChanVpaRank>): Promise<void> {
  rank.value = await promise
  if (rank.value.status === 'warming') startPolling()
  else stopPolling()
}

async function load(): Promise<void> {
  loading.value = true
  error.value = null
  try {
    await apply(props.fetcher ? props.fetcher() : getChanVpaRank({ ranking: ranking.value }))
  } catch (err) {
    error.value = errorMessage(err)
    stopPolling()
  } finally {
    loading.value = false
  }
}

async function refresh(): Promise<void> {
  refreshing.value = true
  error.value = null
  try {
    await apply(props.refresher ? props.refresher() : refreshChanVpaRank({ ranking: ranking.value }))
  } catch (err) {
    error.value = errorMessage(err)
  } finally {
    refreshing.value = false
  }
}

onMounted(() => { void load() })
onBeforeUnmount(stopPolling)
</script>

<template>
  <PanelCard title="沪市 B2 上涨概率榜"
             subtitle="沪市 A 股 · 最近窗口确认的 B2 · 按历史上涨概率排序"
             :loading="loading && !rank" :error="error" @retry="load">
    <div class="rank-toolbar">
      <span class="hint">窗口 {{ windowBars }} 根 · 默认排除 ST/退</span>
      <el-select v-model="ranking" size="small" style="width: 150px" @change="load">
        <el-option label="B2 上涨概率" value="b2_probability" />
        <el-option label="综合分（未验证）" value="composite" />
      </el-select>
      <el-button size="small" :loading="refreshing" @click="refresh">刷新榜单</el-button>
      <span v-if="rank?.generated_at" class="hint">生成于 {{ rank.generated_at }}</span>
      <span v-if="rank?.elapsed_seconds" class="hint">上次耗时 {{ rank.elapsed_seconds }}s</span>
    </div>

    <div v-if="warming" class="warming">
      <el-progress :percentage="percent" :stroke-width="6" />
      <p class="hint">{{ phaseText }} {{ rank?.done ?? 0 }} / {{ rank?.total ?? 0 }}</p>
      <p class="hint">首次扫描需数分钟（预筛沪市全部 A 股，再对候选做完整分析）；完成后按 as_of 缓存。</p>
    </div>

    <p v-if="ranking === 'composite'" class="hint">
      综合分排序尚未通过样本外验证（当前样本内 IC 为负），仅用于研究对照，不作为推荐。
    </p>
    <template v-else-if="rank && rank.rows.length">
      <div class="scroll-x">
        <table class="data-table">
          <thead>
            <tr>
              <th>排名</th><th>证券</th><th>综合分</th><th>建议 / 阶段</th>
              <th>上涨概率</th><th>口径 / 样本</th><th>评分</th><th>可执行</th><th>确认日</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="row in rank.rows" :key="row.security_id" class="rank-row"
                :title="`点击查看 ${row.security_id} 的 ChanVPA 详情`"
                @click="emit('select', row.security_id)">
              <td class="mono">{{ row.rank }}</td>
              <td><SecurityTag :security-id="row.security_id" :name="row.name" /></td>
              <td class="mono">{{ row.composite === null || row.composite === undefined ? '—' : formatNumber(row.composite, 1) }}</td>
              <td>
                {{ row.advice ?? '—' }}
                <span v-if="row.phase_label" class="hint">· 阶段 {{ row.phase }} {{ row.phase_label }}</span>
              </td>
              <td class="mono">
                {{ formatRatioPercent(row.up_probability) }}
                <span v-if="row.edge !== null && row.edge !== undefined" class="edge"
                      :class="row.edge >= 0 ? 'up' : 'down'">
                  {{ row.edge >= 0 ? '+' : '' }}{{ formatNumber(row.edge * 100, 2) }}pp
                </span>
              </td>
              <td>{{ basisLabels[String(row.basis)] ?? row.basis ?? '—' }} · {{ row.sample_size ?? 0 }}</td>
              <td class="mono">{{ formatNumber(row.score, 1) }}<span v-if="row.grade"> / {{ row.grade }}</span></td>
              <td>{{ row.executable ? '是' : '否' }}</td>
              <td class="mono">{{ row.confirmed_on }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <p v-if="coverage" class="hint">
        覆盖：沪市 {{ coverage.universe }} 只（排除 ST/退 {{ coverage.excluded }}）·
        预筛 {{ coverage.prefiltered }} · 候选 {{ coverage.candidates }} ·
        已分析 {{ coverage.analyzed }} · 失败 {{ coverage.failed }} · as_of {{ rank.as_of }}
      </p>
      <p v-if="rank.pooled" class="hint">
        池化基准：{{ rank.pooled.horizon }} 日样本 {{ rank.pooled.sample_size }}，
        上涨率 {{ formatRatioPercent(rank.pooled.up_probability) }}；
        概率 = 个股历史 B2 上涨率向池基准收缩（先验强度 {{ rank.pooled.prior_strength ?? 10 }}），
        未做样本外验证，不构成买卖指令。
      </p>
    </template>

    <StateBlock v-else-if="rank" state="empty" :message="emptyReason" />
  </PanelCard>
</template>

<style scoped>
.rank-toolbar { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 8px; }
.hint { margin: 4px 0 0; font-size: 12px; color: var(--text-muted); }
.warming { padding: 8px 0 4px; }
.scroll-x { overflow-x: auto; }
.data-table { width: 100%; border-collapse: collapse; font-size: 12px; }
.data-table th, .data-table td { padding: 6px 8px; border-bottom: 1px solid var(--border-color); text-align: left; white-space: nowrap; }
.data-table th { color: var(--text-muted); font-weight: 500; }
.rank-row { cursor: pointer; }
.rank-row:hover { background: var(--bg-hover, rgba(255, 255, 255, 0.04)); }
.edge { margin-left: 6px; font-size: 11px; }
.edge.up { color: var(--color-up); }
.edge.down { color: var(--color-down); }
.mono { font-family: var(--font-mono); }
</style>
