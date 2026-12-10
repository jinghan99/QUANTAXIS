<script setup lang="ts">
/** 漏斗单只证券的 AI 研究级建议卡：数字来自后端确定性规则，模型只写解读。 */
import { onMounted, ref, watch } from 'vue'
import PanelCard from '../../../shared/components/PanelCard.vue'
import StatusTag from '../../../shared/components/StatusTag.vue'
import { getFunnelAdvice, type FunnelAdviceResponse } from '../../../api/agent'
import { errorMessage } from '../../../shared/api/client'

const props = defineProps<{ securityId: string; runId?: string | null }>()

const data = ref<FunnelAdviceResponse | null>(null)
const loading = ref(false)
const refreshing = ref(false)
const error = ref<string | null>(null)

async function load(refresh = false): Promise<void> {
  if (!props.securityId) return
  loading.value = true
  refreshing.value = refresh
  error.value = null
  try {
    data.value = await getFunnelAdvice(props.securityId, {
      runId: props.runId || undefined,
      refresh,
    })
  } catch (cause) {
    data.value = null
    error.value = errorMessage(cause)
  } finally {
    loading.value = false
    refreshing.value = false
  }
}

function money(value: number | null | undefined): string {
  return value == null ? '—' : value.toFixed(2)
}

function pct(value: number | null | undefined, digits = 1): string {
  return value == null ? '—' : `${value.toFixed(digits)}%`
}

function tierClass(tier?: string): string {
  if (tier === 'buy') return 'tier-buy'
  if (tier === 'avoid') return 'tier-avoid'
  return 'tier-watch'
}

function replayLabel(status?: string): string {
  if (status === 'available') return '样本可用'
  if (status === 'insufficient_samples') return '样本不足'
  return '不可用'
}

function resultLabel(result: string): string {
  if (result === 'target') return '达标'
  if (result === 'stop') return '失效'
  return '到期'
}

watch(() => [props.securityId, props.runId], () => { void load() })
onMounted(() => { void load() })
</script>

<template>
  <PanelCard title="AI 建议（研究级）"
             :subtitle="data?.card ? `${data.card.as_of_date || '—'} · ${data.card.run_id.slice(0, 8)} · 规则+模型解读` : '确定性档位与价位，模型只负责解释'"
             :loading="loading" :error="error" @retry="load(false)">
    <template #extra>
      <el-button size="small" :loading="refreshing" @click="load(true)">重新生成</el-button>
    </template>

    <div v-if="data?.card" class="advice">
      <div class="tier-row">
        <span class="tier" :class="tierClass(data.card.tier)">{{ data.card.tier_label }}</span>
        <StatusTag :status="data.card.signal === 'buy' ? 'available' : 'degraded'"
                   :label="`漏斗 ${(data.card.signal || '—').toUpperCase()}`" />
        <StatusTag :status="data.card.run_status || 'unavailable'"
                   :label="`扫描 ${data.card.run_status || '—'}`" />
        <span class="muted small">收盘 {{ money(data.card.close) }}</span>
        <span class="muted small">综合 {{ money(data.card.scores?.total) }}</span>
      </div>

      <div class="plan-grid">
        <div class="plan-item">
          <span class="label">入场区（前复权）</span>
          <strong class="mono">{{ money(data.card.plan.entry_low) }} – {{ money(data.card.plan.entry_high) }}</strong>
        </div>
        <div class="plan-item">
          <span class="label">失效价</span>
          <strong class="mono down">{{ money(data.card.plan.stop_loss) }}</strong>
        </div>
        <div class="plan-item">
          <span class="label">目标区</span>
          <strong class="mono up">{{ money(data.card.plan.target_price) }}</strong>
        </div>
        <div class="plan-item">
          <span class="label">风险收益比</span>
          <strong class="mono">{{ data.card.plan.rr_ratio == null ? '—' : `${data.card.plan.rr_ratio.toFixed(2)} : 1` }}</strong>
        </div>
        <div class="plan-item">
          <span class="label">仓位参考</span>
          <strong class="mono">{{ pct(data.card.plan.position_pct) }}</strong>
          <span class="muted small">单笔风险 {{ pct(data.card.plan.risk_budget_pct, 0) }}</span>
        </div>
      </div>

      <div class="narrative">
        <div class="narrative-head">
          <strong>AI 解读</strong>
          <StatusTag :status="data.narrative_status === 'failed' ? 'failed' : data.narrative_status === 'unavailable' ? 'unavailable' : 'available'"
                     :label="data.narrative_status === 'cached' ? '已缓存' : data.narrative_status === 'generated' ? '已生成' : data.narrative_status === 'failed' ? '生成失败' : '不可用'" />
        </div>
        <p v-if="data.narrative">{{ data.narrative }}</p>
        <el-alert v-else type="info" :closable="false" show-icon
                  :title="data.narrative_status === 'failed' ? 'AI 解读生成失败' : 'AI 解读暂不可用'"
                  :description="data.narrative_error || '请在“系统 → AI 模型”配置模型；确定性建议卡仍然可用。'" />
      </div>

      <div class="lists">
        <div>
          <h4>档位依据</h4>
          <ul>
            <li v-for="item in data.card.tier_reasons" :key="item">{{ item }}</li>
          </ul>
        </div>
        <div>
          <h4>证据</h4>
          <ul>
            <li v-for="item in data.card.evidence" :key="item">{{ item }}</li>
          </ul>
        </div>
      </div>

      <div class="risks">
        <h4>风险与数据缺口</h4>
        <el-tag v-for="item in data.card.risks" :key="item" type="warning" effect="plain" size="small" class="risk-tag">
          {{ item }}
        </el-tag>
      </div>

      <div v-if="data.card.replay" class="replay">
        <div class="narrative-head">
          <strong>历史回放</strong>
          <StatusTag :status="data.card.replay.status === 'available' ? 'available' : 'degraded'"
                     :label="replayLabel(data.card.replay.status)" />
          <span class="muted small">样本 {{ data.card.replay.samples }} · 持有 {{ data.card.replay.horizon_days }} 日</span>
        </div>
        <div class="replay-stats">
          <span>胜率 <strong class="mono">{{ pct(data.card.replay.win_rate_pct) }}</strong></span>
          <span>平均收益 <strong class="mono">{{ pct(data.card.replay.avg_return_pct, 2) }}</strong></span>
          <span>最好 <strong class="mono up">{{ pct(data.card.replay.best_pct, 2) }}</strong></span>
          <span>最差 <strong class="mono down">{{ pct(data.card.replay.worst_pct, 2) }}</strong></span>
        </div>
        <p v-if="data.card.replay.status !== 'available'" class="muted small">
          样本少于 {{ data.card.replay.min_samples }} 条，只展示事实，不构成统计结论。
        </p>
        <el-table v-if="data.card.replay.trades.length" :data="data.card.replay.trades" size="small" class="scroll-x">
          <el-table-column prop="as_of" label="扫描日" width="110" />
          <el-table-column prop="entry_date" label="入场日" width="110" />
          <el-table-column label="入场" width="90">
            <template #default="{ row }">{{ money(row.entry) }}</template>
          </el-table-column>
          <el-table-column label="退出" width="90">
            <template #default="{ row }">{{ money(row.exit) }}</template>
          </el-table-column>
          <el-table-column label="收益" width="100">
            <template #default="{ row }">
              <span class="mono" :class="row.return_pct >= 0 ? 'up' : 'down'">{{ pct(row.return_pct, 2) }}</span>
            </template>
          </el-table-column>
          <el-table-column label="结果" width="80">
            <template #default="{ row }">{{ resultLabel(row.result) }}</template>
          </el-table-column>
        </el-table>
        <p class="muted small">{{ data.card.replay.note }}</p>
      </div>

      <p class="disclaimer">{{ data.card.disclaimer }}</p>
    </div>
  </PanelCard>
</template>

<style scoped>
.advice {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.tier-row {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.tier {
  font-weight: 700;
  font-size: 13px;
  padding: 3px 10px;
  border-radius: 999px;
}

.tier-buy {
  color: var(--color-up);
  background: color-mix(in srgb, var(--color-up) 12%, transparent);
}

.tier-watch {
  color: var(--text-muted);
  background: color-mix(in srgb, var(--text-muted) 12%, transparent);
}

.tier-avoid {
  color: var(--color-down);
  background: color-mix(in srgb, var(--color-down) 12%, transparent);
}

.plan-grid {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 10px;
}

.plan-item {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 8px 10px;
  border: 1px solid var(--border-color);
  border-radius: var(--radius-sm);
}

.plan-item .label {
  font-size: 12px;
  color: var(--text-muted);
}

.narrative-head {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 6px;
}

.narrative p {
  margin: 0;
  line-height: 1.7;
  white-space: pre-wrap;
}

.lists {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: 16px;
}

.lists h4,
.risks h4 {
  margin: 0 0 6px;
  font-size: 13px;
}

.lists ul {
  margin: 0;
  padding-left: 18px;
  color: var(--text-muted);
  font-size: 12px;
  line-height: 1.7;
}

.risk-tag {
  margin: 0 6px 6px 0;
}

.replay-stats {
  display: flex;
  gap: 18px;
  flex-wrap: wrap;
  font-size: 12px;
  color: var(--text-muted);
  margin-bottom: 6px;
}

.disclaimer {
  margin: 0;
  font-size: 12px;
  color: var(--text-muted);
}

.up {
  color: var(--color-up);
}

.down {
  color: var(--color-down);
}

.small {
  font-size: 12px;
}

@media (max-width: 1100px) {
  .plan-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
  .lists {
    grid-template-columns: 1fr;
  }
}
</style>
