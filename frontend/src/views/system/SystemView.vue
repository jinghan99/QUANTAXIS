<script setup lang="ts">
import { computed, onMounted } from 'vue'
import { useRouter } from 'vue-router'
import PanelCard from '../../shared/components/PanelCard.vue'
import StatusTag from '../../shared/components/StatusTag.vue'
import { getOverview } from '../../api/market'
import { getReadiness } from '../../api/system'
import { getSignalFeed } from '../../api/signals'
import { useAsync } from '../../shared/composables/useAsync'
import { portalConfig, portalConfigError } from '../../app/config'
import { configuredWorkspaces } from '../../app/navigation'
import { formatCompact, formatDateTime, formatNumber } from '../../shared/utils/format'

const router = useRouter()
const readiness = useAsync(getReadiness)
const overview = useAsync(getOverview)
const signals = useAsync(signal => getSignalFeed({ limit: 1 }, signal))
const strategies = computed(() => configuredWorkspaces(portalConfig.value))
const mongo = computed(() => {
  const server = readiness.data.value?.mongodb_server
  return server ? `${server[0]}:${server[1]}` : '—'
})

onMounted(() => {
  void readiness.run()
  void overview.run()
  void signals.run()
})
</script>

<template>
  <div class="page">
    <div class="spread system-head">
      <div>
        <span class="eyebrow">SYSTEM READINESS</span>
        <h1>系统状态</h1>
        <p class="muted">只读检查后端、数据库、调度与研究工作台连通性。</p>
      </div>
      <div class="row">
        <el-button size="small" type="primary" @click="router.push('/system/signals')">
          信号管理
          <span v-if="signals.data.value?.unread" class="unread-inline">
            {{ formatNumber(signals.data.value?.unread, 0) }} 未读
          </span>
        </el-button>
        <el-button size="small" :loading="readiness.loading.value" @click="readiness.run">重新检测</el-button>
      </div>
    </div>

    <el-alert v-if="portalConfigError" type="warning" :closable="false" show-icon
              :title="`门户配置加载失败：${portalConfigError}`" />

    <div class="grid grid-2">
      <PanelCard title="后端就绪" subtitle="GET /readiness" :loading="readiness.loading.value"
                 :error="readiness.error.value" @retry="readiness.run">
        <div class="status-line">
          <StatusTag :status="readiness.data.value?.status || 'unavailable'" />
          <span class="mono">{{ readiness.data.value?.environment || '—' }}</span>
          <span class="muted">debug={{ readiness.data.value?.debug ? 'on' : 'off' }}</span>
          <span class="muted">autoreload={{ readiness.data.value?.autoreload ? 'on' : 'off' }}</span>
        </div>
        <el-descriptions :column="1" border size="small" class="descriptions">
          <el-descriptions-item label="MongoDB">{{ mongo }}</el-descriptions-item>
          <el-descriptions-item label="数据库">{{ readiness.data.value?.mongodb_database || '—' }}</el-descriptions-item>
          <el-descriptions-item label="调度集合">{{ readiness.data.value?.scheduler_collection || '—' }}</el-descriptions-item>
          <el-descriptions-item label="数据状态">{{ readiness.data.value?.data_status || '—' }}</el-descriptions-item>
        </el-descriptions>
      </PanelCard>

      <PanelCard title="数据规模" subtitle="MongoDB 集合" :loading="overview.loading.value"
                 :error="overview.error.value" @retry="overview.run">
        <div class="count-list">
          <div class="count-row">
            <span>证券列表</span>
            <span class="mono">{{ formatNumber(overview.data.value?.counts.stock_list, 0) }}</span>
          </div>
          <div class="count-row">
            <span>日线记录（估算）</span>
            <span class="mono">{{ formatCompact(overview.data.value?.counts.stock_day) }}</span>
          </div>
          <div class="count-row">
            <span>前复权记录（估算）</span>
            <span class="mono">{{ formatCompact(overview.data.value?.counts.stock_day_qfq) }}</span>
          </div>
          <div class="count-row">
            <span>采集任务</span>
            <span class="mono">{{ formatNumber(overview.data.value?.counts.market_data_tasks, 0) }}</span>
          </div>
        </div>
        <div class="reference-list">
          <div v-for="market in (['SH', 'SZ', 'BJ'] as const)" :key="market" class="reference-row">
            <span class="eyebrow">{{ market }} 最近日期</span>
            <span class="mono">{{ overview.data.value?.reference_dates[market].date || '—' }}</span>
            <span class="muted mono">{{ overview.data.value?.reference_dates[market].security || '—' }}</span>
          </div>
        </div>
        <p class="muted note">计数为 MongoDB 估算值；日期取各市场一只参考证券的最大日期。</p>
      </PanelCard>
    </div>

    <PanelCard title="研究工作台" subtitle="按环境配置启用">
      <div class="strategy-grid">
        <article v-for="item in strategies" :key="item.id" class="strategy-card">
          <div class="spread">
            <span class="eyebrow">{{ item.subtitle }}</span>
            <StatusTag :status="item.enabled ? 'ready' : 'unavailable'"
                       :label="item.enabled ? '已配置' : '未配置'" />
          </div>
          <h3>{{ item.title }}</h3>
          <p class="muted">{{ item.description }}</p>
          <div class="row">
            <el-button size="small" type="primary" :disabled="!item.enabled" @click="router.push(`/strategies/${item.id}`)">
              打开工作台
            </el-button>
            <span class="mono muted">{{ item.url }}</span>
          </div>
          <p v-if="!item.enabled" class="muted note">{{ item.reason }}</p>
        </article>
      </div>
      <p class="note muted">
        环境：{{ portalConfig.label }} · 检测时间 {{ formatDateTime(new Date().toISOString()) }}
      </p>
    </PanelCard>

    <PanelCard title="边界说明">
      <ul class="notes">
        <li>本驾驶舱只读：不触发采集、回测、下单或持仓变更。</li>
        <li>前复权数据按采集任务快照保存，快照未覆盖的日期会明确提示，不会静默切换为不复权。</li>
        <li>账户数据来自现有 QIFI 接口；没有保存过回测账户时显示空态。</li>
      </ul>
    </PanelCard>
  </div>
</template>

<style scoped>
.system-head h1 {
  margin: 6px 0 6px;
  font-size: 24px;
}

.system-head p {
  margin: 0;
  font-size: 12px;
}

.status-line {
  display: flex;
  align-items: center;
  gap: 10px;
  margin-bottom: 12px;
  flex-wrap: wrap;
}

.unread-inline {
  margin-left: 6px;
  padding: 0 6px;
  border-radius: 999px;
  background: rgba(255, 255, 255, 0.16);
  font-size: 10px;
  font-family: var(--font-mono);
}

.descriptions :deep(.el-descriptions__label) {
  width: 120px;
  color: var(--text-secondary);
}

.count-list {
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.count-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 8px 10px;
  border-radius: var(--radius-sm);
  color: var(--text-secondary);
}

.count-row:nth-child(odd) {
  background: rgba(255, 255, 255, 0.02);
}

.count-row .mono {
  color: var(--text-primary);
}

.reference-list {
  margin-top: 12px;
  padding-top: 12px;
  border-top: 1px solid var(--border-color);
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.reference-row {
  display: grid;
  grid-template-columns: 90px 110px 1fr;
  align-items: center;
  gap: 8px;
  font-size: 12px;
}

.strategy-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 12px;
}

.strategy-card {
  border: 1px solid var(--border-color);
  border-radius: var(--radius-md);
  padding: 16px;
  background: var(--bg-surface);
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.strategy-card h3 {
  margin: 0;
  font-size: 16px;
}

.strategy-card p {
  margin: 0;
  font-size: 12px;
  min-height: 34px;
}

.notes {
  margin: 0;
  padding-left: 18px;
  color: var(--text-secondary);
  font-size: 12px;
  line-height: 2;
}

.note {
  font-size: 11px;
  margin: 10px 0 0;
}

@media (max-width: 860px) {
  .strategy-grid {
    grid-template-columns: minmax(0, 1fr);
  }

  .system-head h1 {
    font-size: 20px;
  }
}
</style>
