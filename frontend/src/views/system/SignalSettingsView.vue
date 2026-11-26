<script setup lang="ts">
/** 信号管理：开启/关闭来源与信号类型、选择投递范围、查看投递回执与消息预览。 */
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import PanelCard from '../../shared/components/PanelCard.vue'
import StatCard from '../../shared/components/StatCard.vue'
import StatusTag from '../../shared/components/StatusTag.vue'
import SignalMessageList from '../../shared/components/SignalMessageList.vue'
import {
  getSignalFeed, getSignalSettings, markSignalsRead, refreshSignals, saveSignalSettings,
  type SignalDelivery, type SignalFeed, type SignalMessage, type SignalSettings,
  type SignalSettingsPayload,
} from '../../api/signals'
import { errorMessage } from '../../shared/api/client'
import { formatDateTime, formatNumber } from '../../shared/utils/format'

const router = useRouter()
const loading = ref(false)
const error = ref<string | null>(null)
const payload = ref<SignalSettingsPayload | null>(null)
const draft = ref<SignalSettings | null>(null)
const saving = ref(false)
const refreshing = ref(false)
const receipt = ref<SignalDelivery | null>(null)
const feed = ref<SignalFeed | null>(null)
const feedLoading = ref(false)
const feedError = ref<string | null>(null)
const unreadOnly = ref(false)

const SOURCE_STATUS_LABELS: Record<string, string> = {
  available: '可用', partial: '部分', degraded: '降级', unavailable: '不可用',
  skipped: '跳过', disabled: '已关闭', failed: '失败', completed: '已完成',
}
const CHOICE_LABELS: Record<string, string> = {
  bi: '笔中枢（bi）', xd: '线段中枢（xd）', day: '日线（day）',
}
const SCOPE_HINTS: Record<string, string> = {
  position: '回测/实时账户持仓 + 漏斗模拟盘计划',
  watchlist: '缠论自选（chan_watchlist）',
  other: '全市场扫描中已保存的 VPA / 漏斗信号',
}

const options = computed(() => payload.value?.options ?? null)
const scopeCounts = computed(() => payload.value?.scope_counts ?? null)
const channelKeys = computed(() => Object.keys(options.value?.channels ?? {}))
const messages = computed(() => feed.value?.items ?? [])
const latestDelivery = computed(() => receipt.value ?? feed.value?.latest_delivery ?? null)
const dirty = computed(() => {
  if (!draft.value || !payload.value) return false
  return JSON.stringify(draft.value) !== JSON.stringify(payload.value.settings)
})
const receiptSubtitle = computed(() => (latestDelivery.value
  ? `${latestDelivery.value.dry_run ? '预览' : latestDelivery.value.trigger === 'schedule' ? '定时' : '手动'}投递 · ${formatDateTime(latestDelivery.value.started_at)}`
  : '还没有投递记录'))

function channelEnabled(channel: string): boolean {
  return Boolean(draft.value?.channels[channel]?.enabled)
}

function setChannelEnabled(channel: string, value: boolean): void {
  if (draft.value) draft.value.channels[channel].enabled = value
}

function typeEnabled(channel: string, type: string): boolean {
  return Boolean(draft.value?.channels[channel]?.types[type])
}

function setTypeEnabled(channel: string, type: string, value: boolean): void {
  if (draft.value) draft.value.channels[channel].types[type] = value
}

function paramValue(channel: string, name: string): number | string {
  const raw = draft.value?.channels[channel]?.params?.[name]
  return raw === undefined || raw === null ? '' : raw
}

function setParam(channel: string, name: string, value: number | string): void {
  if (draft.value) draft.value.channels[channel].params[name] = value
}

function choiceLabel(name: string, value: string): string {
  return name === 'basis' || name === 'timeframe' ? (CHOICE_LABELS[value] ?? value) : value
}

function scopeStatus(status: string): string {
  return SOURCE_STATUS_LABELS[status] ?? status
}

function onScopesChange(values: Array<string | number | boolean>): void {
  if (!draft.value) return
  for (const scope of Object.keys(draft.value.scopes)) {
    draft.value.scopes[scope] = values.includes(scope)
  }
}

async function load(): Promise<void> {
  loading.value = true
  error.value = null
  try {
    const data = await getSignalSettings()
    payload.value = data
    draft.value = JSON.parse(JSON.stringify(data.settings)) as SignalSettings
    await loadFeed()
  } catch (cause) {
    error.value = errorMessage(cause)
  } finally {
    loading.value = false
  }
}

async function loadFeed(): Promise<void> {
  feedLoading.value = true
  feedError.value = null
  try {
    feed.value = await getSignalFeed({ limit: 10, unread: unreadOnly.value })
  } catch (cause) {
    feedError.value = errorMessage(cause)
  } finally {
    feedLoading.value = false
  }
}

async function save(): Promise<void> {
  if (!draft.value) return
  saving.value = true
  try {
    await saveSignalSettings({
      channels: draft.value.channels,
      scopes: draft.value.scopes,
      severity_min: draft.value.severity_min,
    })
    ElMessage.success('信号设置已保存，下一次投递按新设置执行')
    await load()
  } catch (cause) {
    ElMessage.error(`保存失败：${errorMessage(cause)}`)
  } finally {
    saving.value = false
  }
}

async function runDelivery(): Promise<void> {
  try {
    await ElMessageBox.confirm(
      '将按当前已保存的设置收集信号，并把消息写入共享 dev 库的 signal_messages 集合；不会下单或改变持仓。',
      '立即检查信号',
      { confirmButtonText: '开始检查', cancelButtonText: '取消', type: 'warning' },
    )
  } catch {
    return
  }
  refreshing.value = true
  try {
    receipt.value = await refreshSignals({ trigger: 'manual' })
    const data = receipt.value
    ElMessage.success(
      `${data.status === 'completed' ? '投递完成' : data.status === 'partial' ? '投递部分完成' : '投递结束'}：` +
      `收集 ${data.counts.collected ?? 0} 条，投递 ${data.counts.delivered ?? 0} 条，` +
      `新增 ${data.counts.inserted ?? 0} 条 / 更新 ${data.counts.updated ?? 0} 条`,
    )
    await loadFeed()
  } catch (cause) {
    ElMessage.error(`检查信号失败：${errorMessage(cause)}`)
  } finally {
    refreshing.value = false
  }
}

async function markAllRead(): Promise<void> {
  try {
    const result = await markSignalsRead({ all: true })
    ElMessage.success(`已标记 ${result.updated} 条消息为已读`)
    await loadFeed()
  } catch (cause) {
    ElMessage.error(`标记已读失败：${errorMessage(cause)}`)
  }
}

async function openMessage(message: SignalMessage): Promise<void> {
  if (!message.read_at) {
    try {
      await markSignalsRead({ message_ids: [message.message_id] })
    } catch {
      // 标记已读失败不阻塞跳转
    }
  }
  if (message.link) void router.push(message.link)
}

onMounted(() => { void load() })
</script>

<template>
  <div class="page">
    <div class="spread page-head">
      <div>
        <span class="eyebrow">SIGNAL CENTER</span>
        <h1>信号管理</h1>
        <p class="muted">
          选择哪些策略信号进入消息中心，以及只对持仓、自选还是全市场扫描结果投递。
          设置只影响消息，不会下单、改仓或触发策略。
        </p>
      </div>
      <div class="row">
        <el-button size="small" @click="router.push('/system')">返回系统状态</el-button>
        <el-button size="small" type="primary" :loading="saving" :disabled="!dirty" @click="save">
          保存设置
        </el-button>
        <el-button size="small" :loading="refreshing" @click="runDelivery">立即检查信号</el-button>
      </div>
    </div>

    <el-alert v-if="error" type="error" :closable="false" show-icon
              :title="`信号设置加载失败：${error}`" />
    <el-alert v-if="dirty" type="warning" :closable="false" show-icon
              title="当前修改尚未保存；「立即检查信号」仍按已保存的设置执行。" />

    <div class="grid grid-4">
      <StatCard label="消息总数" icon="tasks" :loading="loading"
                :value="formatNumber(feed?.summary.total, 0)" hint="signal_messages" />
      <StatCard label="未读" icon="tasks" :loading="loading" tone="warning"
                :value="formatNumber(feed?.summary.unread, 0)" hint="未读消息" />
      <StatCard label="持仓范围" icon="wallet" :loading="loading"
                :value="formatNumber(scopeCounts?.position, 0)" hint="账户持仓 + 模拟盘计划" />
      <StatCard label="自选范围" icon="chart" :loading="loading"
                :value="formatNumber(scopeCounts?.watchlist, 0)" hint="chan_watchlist" />
    </div>

    <div class="grid grid-2-1">
      <PanelCard title="消息来源" subtitle="开启/关闭渠道与信号类型"
                 :loading="loading" :error="error" @retry="load">
        <article v-for="channel in channelKeys" :key="channel" class="channel-card"
                 :class="{ off: !channelEnabled(channel) }">
          <div class="spread channel-head">
            <div class="row">
              <el-switch :model-value="channelEnabled(channel)"
                         @update:model-value="value => setChannelEnabled(channel, Boolean(value))" />
              <strong>{{ options?.channels[channel].label }}</strong>
              <span class="mono muted">{{ channel }}</span>
            </div>
            <span class="muted channel-desc">{{ options?.channels[channel].description }}</span>
          </div>

          <div class="type-row">
            <span class="eyebrow">信号类型</span>
            <el-checkbox v-for="type in options?.channels[channel].types" :key="type.value"
                         :model-value="typeEnabled(channel, type.value)" :disabled="!channelEnabled(channel)"
                         @update:model-value="value => setTypeEnabled(channel, type.value, Boolean(value))">
              {{ type.label }}
              <span class="mono muted type-code">{{ type.value }}</span>
            </el-checkbox>
          </div>

          <div v-if="Object.keys(options?.channels[channel].params ?? {}).length" class="param-row">
            <label v-for="(spec, name) in options?.channels[channel].params" :key="name" class="param">
              <span class="muted">{{ spec.label }}</span>
              <el-select v-if="spec.type === 'choice'"
                         :model-value="String(paramValue(channel, name))"
                         :disabled="!channelEnabled(channel)" size="small" class="param-input"
                         @update:model-value="value => setParam(channel, name, String(value))">
                <el-option v-for="choice in spec.choices" :key="choice"
                           :label="choiceLabel(String(name), choice)" :value="choice" />
              </el-select>
              <el-input-number v-else :model-value="Number(paramValue(channel, name))"
                               :min="spec.min" :max="spec.max"
                               :step="spec.type === 'float' ? 0.5 : 1"
                               :disabled="!channelEnabled(channel)" size="small"
                               controls-position="right" class="param-input"
                               @update:model-value="value => setParam(channel, name, Number(value ?? 0))" />
            </label>
          </div>
        </article>
        <p class="muted note">
          关闭渠道后不再收集该类消息；已投递的历史消息仍保留，可在预览中查看。
        </p>
      </PanelCard>

      <div class="stack">
        <PanelCard title="投递范围" subtitle="持仓 / 自选 / 其他"
                   :loading="loading" :error="error" @retry="load">
          <el-checkbox-group :model-value="Object.keys(draft?.scopes ?? {}).filter(scope => draft?.scopes[scope])"
                             @update:model-value="onScopesChange">
            <el-checkbox v-for="scope in options?.scopes" :key="scope.value" :value="scope.value"
                         class="scope-option">
              <span class="scope-title">{{ scope.label }}</span>
              <span class="muted scope-hint">{{ SCOPE_HINTS[scope.value] }}</span>
            </el-checkbox>
          </el-checkbox-group>
          <div class="scope-counts">
            <div class="count-row">
              <span>持仓证券</span>
              <span class="mono">{{ formatNumber(scopeCounts?.position, 0) }}</span>
            </div>
            <div class="count-row">
              <span>自选证券</span>
              <span class="mono">{{ formatNumber(scopeCounts?.watchlist, 0) }}</span>
            </div>
            <div class="count-row">
              <span>VPA 数据日 / 方向性</span>
              <span class="mono">
                {{ scopeCounts?.other?.vpa_as_of || '—' }} ·
                {{ formatNumber(scopeCounts?.other?.vpa_directional, 0) }} 条
              </span>
            </div>
            <div class="count-row">
              <span>漏斗数据日 / 候选</span>
              <span class="mono">
                {{ scopeCounts?.other?.funnel_as_of || '—' }} ·
                {{ formatNumber(scopeCounts?.other?.funnel_candidates, 0) }} 条
              </span>
            </div>
          </div>
          <p class="muted note">{{ scopeCounts?.other?.note || '范围计数来自后端已保存数据。' }}</p>
        </PanelCard>

        <PanelCard title="最低严重度" subtitle="低于该级别的消息不投递">
          <el-select :model-value="draft?.severity_min" class="severity-select"
                     @update:model-value="value => { if (draft) draft.severity_min = String(value) }">
            <el-option v-for="severity in options?.severities" :key="severity.value"
                       :label="severity.label" :value="severity.value" />
          </el-select>
          <p class="muted note">
            提示 &lt; 警示 &lt; 重要。持仓的看空信号默认按「重要」投递，便于在驾驶舱优先看到。
          </p>
        </PanelCard>
      </div>
    </div>

    <PanelCard title="最近投递回执" :subtitle="receiptSubtitle">
      <template #extra>
        <el-button size="small" :loading="refreshing" @click="runDelivery">立即检查信号</el-button>
      </template>
      <template v-if="latestDelivery">
        <div class="row receipt-head">
          <StatusTag :status="latestDelivery.status" />
          <span class="mono muted">{{ latestDelivery.delivery_id }}</span>
          <span class="muted">数据日 {{ latestDelivery.as_of }}</span>
          <span class="muted">范围 {{ latestDelivery.scopes.join(' / ') }}</span>
          <span class="muted mono">{{ latestDelivery.duration_ms }} ms</span>
          <span class="muted">
            收集 {{ formatNumber(latestDelivery.counts.collected, 0) }} ·
            投递 {{ formatNumber(latestDelivery.counts.delivered, 0) }} ·
            过滤 {{ formatNumber(latestDelivery.counts.filtered, 0) }} ·
            新增 {{ formatNumber(latestDelivery.counts.inserted, 0) }} ·
            更新 {{ formatNumber(latestDelivery.counts.updated, 0) }}
          </span>
        </div>
        <div class="scroll-x">
          <table class="quant-table">
            <thead>
              <tr><th>来源</th><th>状态</th><th>数据日</th><th>检查</th><th>消息</th><th>说明</th></tr>
            </thead>
            <tbody>
              <tr v-for="source in latestDelivery.sources" :key="source.source">
                <td>{{ source.label }} <span class="mono muted">{{ source.source }}</span></td>
                <td><StatusTag :status="source.status" :label="scopeStatus(source.status)" /></td>
                <td class="mono">{{ source.as_of || '—' }}</td>
                <td class="mono">{{ formatNumber(source.scanned, 0) }}</td>
                <td class="mono">{{ formatNumber(source.messages, 0) }}</td>
                <td class="source-notes">{{ source.notes.join('；') || '—' }}</td>
              </tr>
            </tbody>
          </table>
        </div>
        <ul v-if="latestDelivery.notes.length" class="receipt-notes">
          <li v-for="note in latestDelivery.notes" :key="note">{{ note }}</li>
        </ul>
      </template>
      <p v-else class="muted note">
        还没有投递回执。点击「立即检查信号」按当前设置收集一次，定时任务在工作日 18:20 与 21:40 也会自动投递。
      </p>
    </PanelCard>

    <PanelCard title="消息预览" subtitle="最近 10 条 · 按首次投递时间倒序"
               :loading="feedLoading" :error="feedError" :empty="!messages.length"
               empty-text="当前筛选下没有消息；可先检查信号或调整来源与范围"
               @retry="loadFeed">
      <template #extra>
        <el-checkbox :model-value="unreadOnly" @update:model-value="value => { unreadOnly = Boolean(value); void loadFeed() }">
          仅看未读
        </el-checkbox>
        <el-button size="small" text :disabled="!feed?.summary.unread" @click="markAllRead">全部已读</el-button>
      </template>
      <SignalMessageList :items="messages" @open="openMessage" />
    </PanelCard>
  </div>
</template>

<style scoped>
.page-head h1 {
  margin: 6px 0;
  font-size: 24px;
}

.page-head p {
  margin: 0;
  font-size: 12px;
  max-width: 720px;
}

.channel-card {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 10px 12px;
  border: 1px solid var(--border-color);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
}

.channel-card + .channel-card {
  margin-top: 8px;
}

.channel-card.off {
  opacity: 0.62;
}

.channel-head {
  gap: 10px;
}

.channel-desc {
  font-size: 11px;
  text-align: right;
  max-width: 420px;
}

.type-row {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}

.type-code {
  font-size: 10px;
}

.param-row {
  display: flex;
  gap: 14px;
  flex-wrap: wrap;
}

.param {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 11px;
}

.param-input {
  width: 150px;
}

.scope-option {
  display: flex;
  align-items: flex-start;
  height: auto;
  margin-right: 0;
  padding: 6px 0;
}

.scope-title {
  font-size: 12px;
}

.scope-hint {
  display: block;
  font-size: 10px;
  line-height: 1.5;
}

.scope-counts {
  margin-top: 8px;
  padding-top: 8px;
  border-top: 1px solid var(--border-color);
}

.count-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 4px 6px;
  font-size: 12px;
  color: var(--text-secondary);
}

.count-row .mono {
  color: var(--text-primary);
}

.severity-select {
  width: 180px;
}

.receipt-head {
  gap: 10px;
  margin-bottom: 10px;
  font-size: 11px;
}

.quant-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12px;
}

.quant-table th,
.quant-table td {
  padding: 7px 9px;
  text-align: left;
  border-bottom: 1px solid var(--border-color);
  white-space: nowrap;
}

.quant-table th {
  color: var(--text-muted);
  font-weight: 500;
  font-size: 11px;
}

.source-notes {
  white-space: normal;
  min-width: 220px;
  color: var(--text-secondary);
  font-size: 11px;
}

.receipt-notes {
  margin: 8px 0 0;
  padding-left: 18px;
  color: var(--text-secondary);
  font-size: 11px;
}

.note {
  font-size: 11px;
  margin: 10px 0 0;
}

@media (max-width: 1200px) {
  .channel-desc {
    text-align: left;
  }
}
</style>
