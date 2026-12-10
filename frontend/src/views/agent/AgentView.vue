<script setup lang="ts">
/** AI 研究助手：只读工具调用 + 可追溯的行情/策略问答。 */
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import PanelCard from '../../shared/components/PanelCard.vue'
import StatusTag from '../../shared/components/StatusTag.vue'
import StateBlock from '../../shared/components/StateBlock.vue'
import {
  AGENT_STATUS_LABELS,
  AGENT_TOOL_STATUS_LABELS,
  chatWithAgent,
  getAgentHealth,
  getAgentRun,
  listAgentRuns,
  streamAgent,
  type AgentChatResult,
  type AgentHealth,
  type AgentRunDetail,
  type AgentRunSummary,
  type AgentStreamEvent,
} from '../../api/agent'
import { errorMessage } from '../../shared/api/client'
import { formatDateTime } from '../../shared/utils/format'

interface ChatEntry {
  id: string
  role: 'user' | 'assistant' | 'error'
  text: string
  status?: string
  citations?: AgentChatResult['citations']
  warnings?: string[]
  runId?: string
  asOf?: string
}

interface ToolProgress {
  key: string
  label: string
  status: string
  error?: string | null
}

const router = useRouter()
const health = ref<AgentHealth | null>(null)
const healthLoading = ref(false)
const healthError = ref<string | null>(null)
const question = ref('')
const asOf = ref(new Date().toISOString().slice(0, 10))
const security = ref('')
const entries = ref<ChatEntry[]>([])
const progress = ref<ToolProgress[]>([])
const sending = ref(false)
const controller = ref<AbortController | null>(null)
const runs = ref<AgentRunSummary[]>([])
const runsLoading = ref(false)
const runsError = ref<string | null>(null)
const detail = ref<AgentRunDetail | null>(null)
const detailLoading = ref(false)
const detailError = ref<string | null>(null)
const drawer = ref(false)

const ready = computed(() => health.value?.status === 'available')
const canSend = computed(() => ready.value && !sending.value && question.value.trim().length > 0)
const healthLabel = computed(() => AGENT_STATUS_LABELS[health.value?.status || 'unavailable'] || '不可用')

async function loadHealth() {
  healthLoading.value = true
  healthError.value = null
  try {
    health.value = await getAgentHealth()
  } catch (cause) {
    healthError.value = errorMessage(cause)
    health.value = { status: 'unavailable', error: healthError.value }
  } finally {
    healthLoading.value = false
  }
}

async function loadRuns() {
  runsLoading.value = true
  runsError.value = null
  try {
    runs.value = (await listAgentRuns(20)).items
  } catch (cause) {
    runsError.value = errorMessage(cause)
  } finally {
    runsLoading.value = false
  }
}

function pushEntry(entry: ChatEntry) {
  entries.value = [...entries.value, entry]
}

function handleEvent(event: AgentStreamEvent) {
  if (event.type === 'tool_started') {
    progress.value = [...progress.value, {
      key: `${progress.value.length}-${String(event.tool)}`,
      label: String(event.label || event.tool),
      status: 'running',
    }]
  } else if (event.type === 'tool_finished') {
    const key = progress.value.findIndex(item => item.label === (event.label || event.tool) && item.status === 'running')
    if (key >= 0) {
      const next = [...progress.value]
      next[key] = { ...next[key], status: String(event.status || 'ok'), error: (event.error as string) || null }
      progress.value = next
    }
  } else if (event.type === 'answer') {
    const result = event as unknown as AgentChatResult
    pushEntry({
      id: result.run_id,
      role: 'assistant',
      text: result.answer,
      status: result.status,
      citations: result.citations,
      warnings: result.warnings,
      runId: result.run_id,
      asOf: result.as_of,
    })
  } else if (event.type === 'error') {
    pushEntry({
      id: `err-${Date.now()}`,
      role: 'error',
      text: String(event.error || '分析失败'),
      status: String(event.status || 'failed'),
    })
  }
}

async function send() {
  if (!canSend.value) return
  const text = question.value.trim()
  pushEntry({ id: `u-${Date.now()}`, role: 'user', text })
  question.value = ''
  progress.value = []
  sending.value = true
  controller.value = new AbortController()
  let answered = false
  try {
    await streamAgent(text, {
      as_of: asOf.value,
      security: security.value.trim() || undefined,
      signal: controller.value.signal,
      onEvent: event => {
        if (event.type === 'answer') answered = true
        handleEvent(event)
      },
    })
    if (!answered) throw new Error('流式响应未返回结果')
  } catch (cause) {
    if ((cause as Error)?.name === 'AbortError') {
      ElMessage.info('已取消本次分析')
    } else {
      // 代理不支持 SSE 时回退到一次性 JSON 接口，保证功能可用。
      try {
        const result = await chatWithAgent(text, {
          as_of: asOf.value,
          security: security.value.trim() || undefined,
        })
        pushEntry({
          id: result.run_id, role: 'assistant', text: result.answer, status: result.status,
          citations: result.citations, warnings: result.warnings,
          runId: result.run_id, asOf: result.as_of,
        })
      } catch (fallbackCause) {
        pushEntry({
          id: `err-${Date.now()}`, role: 'error',
          text: errorMessage(fallbackCause), status: 'failed',
        })
      }
    }
  } finally {
    sending.value = false
    controller.value = null
    void loadRuns()
  }
}

function cancel() {
  controller.value?.abort()
}

function retryDetail() {
  if (detail.value?.run.run_id) void openRun(detail.value.run.run_id)
}

async function openRun(runId: string) {
  drawer.value = true
  detailLoading.value = true
  detailError.value = null
  detail.value = null
  try {
    detail.value = await getAgentRun(runId)
  } catch (cause) {
    detailError.value = errorMessage(cause)
  } finally {
    detailLoading.value = false
  }
}

function toolStatusLabel(status: string): string {
  return AGENT_TOOL_STATUS_LABELS[status] || status
}

onMounted(() => {
  void loadHealth()
  void loadRuns()
})
</script>

<template>
  <div class="agent-page">
    <header class="page-head">
      <div>
        <h2>AI 研究助手</h2>
        <p class="muted">
          只读问答：所有数字来自本地已采集数据，回答附带工具与 as_of；不构成投资建议。
        </p>
      </div>
      <div class="head-actions">
        <StatusTag :status="health?.status || 'unavailable'" :label="healthLabel" />
        <el-button size="small" :loading="healthLoading" @click="loadHealth">重新检测</el-button>
        <el-button size="small" @click="router.push('/system/agent')">模型配置</el-button>
      </div>
    </header>

    <el-alert v-if="healthLoading" type="info" :closable="false" show-icon title="正在检测模型配置…" />
    <div v-else-if="!ready" class="not-ready">
      <StateBlock state="empty" :message="health?.error || '尚未配置可用的模型提供方'" />
      <el-button type="primary" @click="router.push('/system/agent')">前往配置模型</el-button>
    </div>

    <div v-else class="layout">
      <PanelCard title="提问" subtitle="工具调用会实时显示" class="chat">
        <div class="controls">
          <el-date-picker v-model="asOf" type="date" value-format="YYYY-MM-DD"
                          :clearable="false" placeholder="as_of" style="width: 160px" />
          <el-input v-model="security" placeholder="可选：证券代码 SH:600000" style="max-width: 220px" />
          <span class="muted small">as_of 之后的数据不会被使用。</span>
        </div>
        <el-input v-model="question" type="textarea" :rows="3" maxlength="2000" show-word-limit
                  placeholder="例如：SH:600000 最近 20 个交易日的前复权走势如何？数据覆盖到哪一天？" />
        <div class="send-row">
          <el-button type="primary" :loading="sending" :disabled="!canSend" @click="send">开始分析</el-button>
          <el-button v-if="sending" @click="cancel">取消</el-button>
        </div>

        <div v-if="progress.length" class="progress">
          <div v-for="item in progress" :key="item.key" class="progress-item">
            <StatusTag :status="item.status === 'running' ? 'running' : item.status"
                       :label="item.status === 'running' ? '查询中' : toolStatusLabel(item.status)" />
            <span>{{ item.label }}</span>
            <span v-if="item.error" class="muted small">{{ item.error }}</span>
          </div>
        </div>

        <div class="entries">
          <el-empty v-if="!entries.length && !sending" description="还没有提问记录" :image-size="60" />
          <article v-for="entry in entries" :key="entry.id" class="entry" :class="entry.role">
            <header>
              <strong>{{ entry.role === 'user' ? '我' : entry.role === 'assistant' ? '研究助手' : '错误' }}</strong>
              <StatusTag v-if="entry.status" :status="entry.status"
                         :label="AGENT_STATUS_LABELS[entry.status || ''] || entry.status" />
              <span v-if="entry.asOf" class="muted small">as_of {{ entry.asOf }}</span>
              <el-button v-if="entry.runId" text size="small" @click="openRun(entry.runId)">运行详情</el-button>
            </header>
            <p class="answer">{{ entry.text }}</p>
            <el-alert v-if="entry.warnings?.length" type="warning" :closable="false" show-icon
                      :title="entry.warnings.join('；')" />
            <div v-if="entry.citations?.length" class="citations">
              <span class="muted small">引用：</span>
              <el-tag v-for="citation in entry.citations" :key="`${citation.tool}-${citation.as_of}`"
                      size="small" type="info" effect="plain">
                {{ citation.label }} @ {{ citation.as_of || '—' }} · {{ toolStatusLabel(citation.status) }}
              </el-tag>
            </div>
          </article>
          <p v-if="sending" class="muted small">正在分析…</p>
        </div>
      </PanelCard>

      <PanelCard title="最近运行" subtitle="GET /agent/runs" :loading="runsLoading" :error="runsError"
                 class="runs" @retry="loadRuns">
        <el-empty v-if="!runs.length" description="还没有运行记录" :image-size="48" />
        <button v-for="run in runs" :key="run.run_id" class="run-item" @click="openRun(run.run_id)">
          <div class="run-head">
            <StatusTag :status="run.status" :label="AGENT_STATUS_LABELS[run.status] || run.status" />
            <span class="muted small">{{ formatDateTime(run.created_at) }}</span>
          </div>
          <p class="run-question">{{ run.question }}</p>
          <p class="muted small">
            {{ run.model?.model || '—' }} · 工具 {{ run.tool_count ?? 0 }} 次
            · {{ run.latency_ms ? `${run.latency_ms} ms` : '—' }}
          </p>
        </button>
      </PanelCard>
    </div>

    <el-drawer v-model="drawer" title="运行详情" size="560px">
      <StateBlock :state="detailLoading ? 'loading' : detailError ? 'error' : 'ready'"
                  :message="detailError || ''" @retry="retryDetail">
        <div v-if="detail" class="detail">
          <div class="detail-head">
            <StatusTag :status="detail.run.status" :label="AGENT_STATUS_LABELS[detail.run.status] || detail.run.status" />
            <span class="mono small">{{ detail.run.run_id }}</span>
          </div>
          <p>{{ detail.run.question }}</p>
          <p class="muted small">
            模型 {{ (detail.run.model as { model?: string } | undefined)?.model || '—' }}
            · as_of {{ detail.run.as_of || '—' }}
            · {{ detail.run.latency_ms ? `${detail.run.latency_ms} ms` : '—' }}
          </p>
          <h4>工具调用</h4>
          <el-empty v-if="!detail.tool_calls.length" description="没有工具调用" :image-size="40" />
          <div v-for="call in detail.tool_calls" :key="`${call.tool}-${call.as_of}`" class="detail-tool">
            <StatusTag :status="call.status" :label="toolStatusLabel(call.status)" />
            <span class="mono small">{{ call.tool }}</span>
            <span class="muted small">{{ call.elapsed_ms }} ms</span>
            <span v-if="call.error" class="muted small">{{ call.error }}</span>
          </div>
          <h4>消息</h4>
          <div v-for="message in detail.messages" :key="message.seq" class="detail-message">
            <span class="mono small">{{ message.role }}</span>
            <p class="small">{{ message.content }}</p>
          </div>
        </div>
      </StateBlock>
    </el-drawer>
  </div>
</template>

<style scoped>
.agent-page {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.page-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
}

.page-head h2 {
  margin: 0 0 4px;
  font-size: 18px;
}

.head-actions {
  display: flex;
  align-items: center;
  gap: 8px;
}

.layout {
  display: grid;
  grid-template-columns: minmax(0, 1.8fr) minmax(260px, 1fr);
  gap: 16px;
  align-items: start;
}

.controls {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  margin-bottom: 10px;
}

.send-row {
  display: flex;
  gap: 8px;
  margin-top: 10px;
}

.progress {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-top: 12px;
  padding: 8px 10px;
  border: 1px dashed var(--border-color);
  border-radius: var(--radius-sm);
}

.progress-item {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 12px;
}

.entries {
  display: flex;
  flex-direction: column;
  gap: 12px;
  margin-top: 16px;
}

.entry {
  border: 1px solid var(--border-color);
  border-radius: var(--radius-sm);
  padding: 10px 12px;
  background: var(--bg-panel);
}

.entry.user {
  border-left: 3px solid var(--color-primary);
}

.entry.error {
  border-left: 3px solid var(--color-down);
}

.entry header {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 6px;
  flex-wrap: wrap;
}

.answer {
  white-space: pre-wrap;
  line-height: 1.7;
  margin: 0;
}

.citations {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
  margin-top: 8px;
}

.run-item {
  display: block;
  width: 100%;
  text-align: left;
  border: 1px solid var(--border-color);
  border-radius: var(--radius-sm);
  background: transparent;
  padding: 8px 10px;
  margin-bottom: 8px;
  cursor: pointer;
  color: inherit;
  transition: border-color var(--transition);
}

.run-item:hover {
  border-color: var(--color-primary);
}

.run-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.run-question {
  margin: 6px 0;
  font-size: 13px;
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.not-ready {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 12px;
}

.detail {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.detail-head {
  display: flex;
  align-items: center;
  gap: 8px;
}

.detail-tool {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 4px 0;
  border-bottom: 1px dashed var(--border-color);
}

.detail-message {
  border-top: 1px solid var(--border-color);
  padding-top: 6px;
}

.detail-message p {
  white-space: pre-wrap;
  margin: 4px 0;
}

.small {
  font-size: 12px;
}

@media (max-width: 1100px) {
  .layout {
    grid-template-columns: 1fr;
  }
}
</style>
