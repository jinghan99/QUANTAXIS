<script setup lang="ts">
/** 系统 → AI 模型：只读研究助手的模型提供方配置与连通性测试。 */
import { computed, onMounted, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import PanelCard from '../../shared/components/PanelCard.vue'
import StatusTag from '../../shared/components/StatusTag.vue'
import {
  AGENT_STATUS_LABELS,
  PROVIDER_TYPE_LABELS,
  getAgentHealth,
  getAgentSettings,
  saveAgentSettings,
  testAgentSettings,
  type AgentHealth,
  type AgentProviderInput,
  type AgentProviderType,
  type AgentSettingsResponse,
  type AgentTestResult,
} from '../../api/agent'
import { errorMessage } from '../../shared/api/client'
import { formatDateTime } from '../../shared/utils/format'

interface DraftProvider extends AgentProviderInput {
  has_key: boolean
  key_hint: string
}

const loading = ref(false)
const error = ref<string | null>(null)
const payload = ref<AgentSettingsResponse | null>(null)
const drafts = ref<Record<string, DraftProvider>>({})
const active = ref<string | null>(null)
const removed = ref<string[]>([])
const selected = ref<string | null>(null)
const saving = ref(false)
const testing = ref(false)
const testResult = ref<AgentTestResult | null>(null)
const health = ref<AgentHealth | null>(null)
const dialogVisible = ref(false)
const newId = ref('')
const newLabel = ref('')

const typeOptions = computed(() => payload.value?.options.types ?? [
  { value: 'openai_compatible' as AgentProviderType, label: 'OpenAI 兼容' },
  { value: 'ollama' as AgentProviderType, label: 'Ollama 本地' },
])
const defaults = computed(() => payload.value?.options.defaults ?? {
  temperature: 0, max_steps: 6, timeout_s: 60, ollama_base_url: 'http://127.0.0.1:11434/v1',
})
const providerIds = computed(() => Object.keys(drafts.value).sort())
const EMPTY_DRAFT: DraftProvider = {
  label: '', type: 'openai_compatible', base_url: '', model: '',
  temperature: 0, max_steps: 6, timeout_s: 60, api_key: '', has_key: false, key_hint: '',
}
const current = computed<DraftProvider>(() => (
  selected.value ? drafts.value[selected.value] ?? EMPTY_DRAFT : EMPTY_DRAFT))
const hasCurrent = computed(() => Boolean(selected.value && drafts.value[selected.value]))
const isNew = computed(() => Boolean(selected.value && !payload.value?.settings.providers[selected.value]))
const keyHint = computed(() => {
  if (current.value.has_key) return `已保存：${current.value.key_hint || '****'}（留空表示不修改）`
  return current.value.type === 'ollama' ? '本地模型可留空' : '尚未设置，必须填写'
})
const dirty = computed(() => {
  if (!payload.value) return false
  return removed.value.length > 0
    || JSON.stringify(drafts.value) !== JSON.stringify(buildDrafts(payload.value))
    || active.value !== payload.value.settings.active
})

function buildDrafts(source: AgentSettingsResponse): Record<string, DraftProvider> {
  const result: Record<string, DraftProvider> = {}
  for (const [id, provider] of Object.entries(source.settings.providers)) {
    result[id] = {
      label: provider.label,
      type: provider.type,
      base_url: provider.base_url,
      model: provider.model,
      temperature: provider.temperature,
      max_steps: provider.max_steps,
      timeout_s: provider.timeout_s,
      api_key: '',
      has_key: provider.has_key,
      key_hint: provider.key_hint,
    }
  }
  return result
}

async function load() {
  loading.value = true
  error.value = null
  try {
    const [response, healthResponse] = await Promise.all([
      getAgentSettings(),
      getAgentHealth().catch(cause => ({ status: 'unavailable', error: errorMessage(cause) } as AgentHealth)),
    ])
    payload.value = response
    drafts.value = buildDrafts(response)
    active.value = response.settings.active
    removed.value = []
    health.value = healthResponse
    if (!selected.value || !drafts.value[selected.value]) {
      selected.value = response.settings.active || Object.keys(drafts.value)[0] || null
    }
  } catch (cause) {
    error.value = errorMessage(cause)
  } finally {
    loading.value = false
  }
}

function addProvider() {
  const id = newId.value.trim()
  if (!/^[a-z0-9_-]{1,32}$/.test(id)) {
    ElMessage.error('提供方 ID 只能包含小写字母、数字、下划线或短横线')
    return
  }
  if (drafts.value[id]) {
    ElMessage.error('该提供方 ID 已存在')
    return
  }
  drafts.value[id] = {
    label: newLabel.value.trim() || id,
    type: 'openai_compatible',
    base_url: '',
    model: '',
    temperature: defaults.value.temperature,
    max_steps: defaults.value.max_steps,
    timeout_s: defaults.value.timeout_s,
    api_key: '',
    has_key: false,
    key_hint: '',
  }
  active.value = active.value || id
  selected.value = id
  dialogVisible.value = false
  newId.value = ''
  newLabel.value = ''
}

async function removeProvider() {
  const id = selected.value
  if (!id) return
  const existing = Boolean(payload.value?.settings.providers[id])
  if (existing) {
    try {
      await ElMessageBox.confirm(
        `删除提供方 ${id}？保存后生效，历史运行记录不受影响。`, '删除提供方',
        { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消' })
    } catch {
      return
    }
    removed.value = [...new Set([...removed.value, id])]
  }
  delete drafts.value[id]
  if (active.value === id) active.value = Object.keys(drafts.value)[0] ?? null
  selected.value = Object.keys(drafts.value).sort()[0] ?? null
  testResult.value = null
}

function validate(): string | null {
  if (!Object.keys(drafts.value).length) return '至少保留一个模型提供方'
  for (const [id, draft] of Object.entries(drafts.value)) {
    if (!draft.model.trim()) return `${id} 需要填写模型名称`
    if (draft.type === 'openai_compatible' && !draft.base_url.trim()) {
      return `${id} 需要填写 base_url`
    }
    if (draft.type === 'openai_compatible' && !draft.has_key && !draft.api_key?.trim()) {
      return `${id} 需要填写 api_key`
    }
  }
  return null
}

async function save() {
  const problem = validate()
  if (problem) {
    ElMessage.error(problem)
    return
  }
  saving.value = true
  try {
    const providers: Record<string, AgentProviderInput> = {}
    for (const [id, draft] of Object.entries(drafts.value)) {
      providers[id] = {
        label: draft.label,
        type: draft.type,
        base_url: draft.base_url,
        model: draft.model,
        temperature: draft.temperature,
        max_steps: draft.max_steps,
        timeout_s: draft.timeout_s,
        ...(draft.api_key?.trim() ? { api_key: draft.api_key.trim() } : {}),
      }
    }
    const response = await saveAgentSettings({
      active: active.value,
      providers,
      remove: removed.value,
    })
    payload.value = { ...(payload.value as AgentSettingsResponse), settings: response.settings }
    drafts.value = buildDrafts(payload.value)
    active.value = response.settings.active
    removed.value = []
    health.value = await getAgentHealth().catch(() => null)
    ElMessage.success('模型配置已保存')
  } catch (cause) {
    ElMessage.error(`保存失败：${errorMessage(cause)}`)
  } finally {
    saving.value = false
  }
}

async function testConnection() {
  if (!selected.value) return
  if (isNew.value) {
    ElMessage.warning('请先保存新提供方，再测试连接')
    return
  }
  testing.value = true
  testResult.value = null
  try {
    testResult.value = await testAgentSettings(selected.value)
    if (testResult.value.status === 'available') ElMessage.success('连接成功')
    else ElMessage.error(`连接失败：${testResult.value.error || '未知错误'}`)
  } catch (cause) {
    testResult.value = { status: 'failed', error: errorMessage(cause) }
    ElMessage.error(`连接失败：${errorMessage(cause)}`)
  } finally {
    testing.value = false
  }
}

function applyDefaults() {
  current.value.temperature = defaults.value.temperature
  current.value.max_steps = defaults.value.max_steps
  current.value.timeout_s = defaults.value.timeout_s
  if (current.value.type === 'ollama' && !current.value.base_url) {
    current.value.base_url = defaults.value.ollama_base_url
  }
}

function onTypeChange(value: AgentProviderType) {
  if (value === 'ollama' && !current.value.base_url) {
    current.value.base_url = defaults.value.ollama_base_url
  }
}

onMounted(load)
</script>

<template>
  <div class="agent-settings">
    <header class="page-head">
      <div>
        <h2>AI 模型</h2>
        <p class="muted">
          只读研究助手使用的模型提供方。变更只影响新发起的提问，历史运行记录保留当时的模型快照。
        </p>
      </div>
      <el-button size="small" :loading="loading" @click="load">重新加载</el-button>
    </header>

    <el-alert type="warning" :closable="false" show-icon
              title="密钥明文存储于共享 MongoDB（dev/prod 共用），接口不会回传明文；仅限内网可信环境使用。" />

    <PanelCard title="运行状态" subtitle="GET /agent/health"
               :loading="loading" :error="error" @retry="load">
      <div class="status-row">
        <StatusTag :status="health?.status || 'unavailable'"
                   :label="AGENT_STATUS_LABELS[health?.status || 'unavailable']" />
        <span v-if="health?.label" class="mono">{{ health.label }}</span>
        <span v-if="health?.model" class="mono">{{ health.model }}</span>
        <span v-if="health?.config_version" class="muted">配置版本 {{ health.config_version }}</span>
        <span v-if="health?.engine === 'missing'" class="muted">依赖未安装（langgraph）</span>
      </div>
      <el-alert v-if="health?.error" type="info" :closable="false" show-icon :title="health.error" />
      <p class="muted small">
        配置更新：{{ payload?.settings.updated_at ? formatDateTime(payload.settings.updated_at) : '—' }}
        · 操作人：{{ payload?.settings.updated_by || '—' }}
      </p>
    </PanelCard>

    <PanelCard title="模型提供方" subtitle="单选生效；密钥只写不读">
      <div class="provider-list">
        <div v-for="id in providerIds" :key="id" class="provider-item"
             :class="{ selected: selected === id }" @click="selected = id">
          <el-radio :model-value="active || ''" :value="id" @change="active = id" @click.stop>
            <span class="provider-name">{{ drafts[id].label || id }}</span>
          </el-radio>
          <span class="mono muted">{{ id }}</span>
          <span class="muted small">{{ PROVIDER_TYPE_LABELS[drafts[id].type] }} · {{ drafts[id].model || '未填写模型' }}</span>
        </div>
        <el-empty v-if="!providerIds.length" description="还没有模型提供方" :image-size="48" />
      </div>
      <template #extra>
        <el-button size="small" @click="dialogVisible = true">新增提供方</el-button>
        <el-button size="small" type="danger" plain :disabled="!selected" @click="removeProvider">删除</el-button>
      </template>
    </PanelCard>

    <PanelCard v-if="hasCurrent" :title="`提供方配置 · ${selected}`"
               :subtitle="isNew ? '尚未保存' : '留空的密钥表示沿用已保存值'">
      <el-form label-width="120px" label-position="left" class="form">
        <el-form-item label="名称">
          <el-input v-model="current.label" maxlength="40" placeholder="例如 DeepSeek" />
        </el-form-item>
        <el-form-item label="接入方式">
          <el-select v-model="current.type" style="width: 100%" @change="onTypeChange">
            <el-option v-for="option in typeOptions" :key="option.value"
                       :label="option.label" :value="option.value" />
          </el-select>
        </el-form-item>
        <el-form-item label="base_url">
          <el-input v-model="current.base_url" maxlength="300"
                    :placeholder="current.type === 'ollama' ? defaults.ollama_base_url : 'https://api.deepseek.com/v1'" />
          <p class="muted small">Ollama 使用 OpenAI 兼容端点，通常以 /v1 结尾。</p>
        </el-form-item>
        <el-form-item label="模型">
          <el-input v-model="current.model" maxlength="120" placeholder="例如 deepseek-chat / qwen2.5:14b" />
        </el-form-item>
        <el-form-item label="api_key">
          <el-input v-model="current.api_key" type="password" show-password maxlength="300"
                    :placeholder="keyHint" autocomplete="new-password" />
          <p class="muted small">{{ keyHint }}</p>
        </el-form-item>
        <el-form-item label="temperature">
          <el-input-number v-model="current.temperature" :min="0" :max="2" :step="0.1" />
        </el-form-item>
        <el-form-item label="最大步数">
          <el-input-number v-model="current.max_steps" :min="1" :max="12" />
          <span class="muted small">一次提问内模型最多规划几轮工具调用。</span>
        </el-form-item>
        <el-form-item label="超时（秒）">
          <el-input-number v-model="current.timeout_s" :min="5" :max="120" />
        </el-form-item>
        <el-form-item>
          <el-button type="primary" :loading="saving" :disabled="!dirty && !isNew" @click="save">保存配置</el-button>
          <el-button :loading="testing" :disabled="isNew" @click="testConnection">测试连接</el-button>
          <el-button text @click="applyDefaults">恢复默认参数</el-button>
        </el-form-item>
      </el-form>

      <el-alert v-if="testResult" :type="testResult.status === 'available' ? 'success' : 'error'"
                :closable="false" show-icon
                :title="testResult.status === 'available'
                  ? `连接成功 · ${testResult.model || current.model} · ${testResult.latency_ms} ms`
                  : `连接失败：${testResult.error || '未知错误'}`" />
      <p v-if="dirty" class="muted small">有未保存的修改；「测试连接」使用已保存的配置。</p>
    </PanelCard>

    <el-dialog v-model="dialogVisible" title="新增模型提供方" width="420px">
      <el-form label-width="90px">
        <el-form-item label="ID">
          <el-input v-model="newId" maxlength="32" placeholder="小写字母/数字/下划线，如 deepseek" />
        </el-form-item>
        <el-form-item label="名称">
          <el-input v-model="newLabel" maxlength="40" placeholder="显示名称，可留空" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">取消</el-button>
        <el-button type="primary" @click="addProvider">创建</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.agent-settings {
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

.status-row {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}

.provider-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.provider-item {
  display: grid;
  grid-template-columns: minmax(120px, 1.2fr) 1fr 1.4fr;
  align-items: center;
  gap: 10px;
  padding: 8px 10px;
  border: 1px solid var(--border-color);
  border-radius: var(--radius-sm);
  cursor: pointer;
  transition: border-color var(--transition);
}

.provider-item.selected {
  border-color: var(--color-primary);
}

.provider-name {
  font-weight: 600;
}

.form {
  max-width: 760px;
}

.small {
  font-size: 12px;
}

@media (max-width: 860px) {
  .provider-item {
    grid-template-columns: 1fr;
  }
}
</style>
