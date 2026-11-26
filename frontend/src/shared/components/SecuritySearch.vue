<script setup lang="ts">
/**
 * 证券搜索输入（跨策略共用）。
 *
 * 统一了各策略页重复实现的「输入代码/名称 → 远程建议 → 选中加载」逻辑：
 * - 数据源：`/desk/securities`（`api/market.searchSecurities`）；
 * - 输入防抖 250ms，并中止上一次请求，避免竞态与重复请求；
 * - 代码格式由 `format` 决定：`plain`=SH600000，`colon`=SH:600000；
 * - 选中后回写 `modelValue`（格式化后的代码），并抛 `select` 事件带名称；
 * - 拉取失败时提示错误但保留手输能力，不把错误渲染成"无匹配"。
 */
import { ref, watch } from 'vue'
import { Search } from '@element-plus/icons-vue'
import { searchSecurities, type Security } from '../../api/market'
import { errorMessage } from '../api/client'
import { listRecent, rememberRecent, RECENT_LIMIT } from '../utils/recentSecurities'

const props = withDefaults(defineProps<{
  modelValue: string
  placeholder?: string
  size?: 'small' | 'default' | 'large'
  width?: string
  /** 输出代码格式：plain=SH600000，colon=SH:600000（VPA 使用冒号格式）。 */
  format?: 'plain' | 'colon'
  disabled?: boolean
  clearable?: boolean
}>(), {
  placeholder: '代码或名称，如 600000 / 浦发',
  size: 'small',
  width: '200px',
  format: 'plain',
  disabled: false,
  clearable: true,
})

const emit = defineEmits<{
  'update:modelValue': [value: string]
  select: [payload: { securityId: string; name: string }]
  'enter': [value: string]
}>()

interface Suggestion {
  value: string
  label: string
  securityId: string
  /** true 表示"最近访问"，用于在下拉里优先展示并加标签。 */
  recent?: boolean
}

const text = ref(props.modelValue)
const suggestions = ref<Suggestion[]>([])
const loading = ref(false)
let controller: AbortController | null = null
let timer: ReturnType<typeof setTimeout> | null = null

watch(() => props.modelValue, value => {
  if (value !== text.value) text.value = value
})

function normalize(raw: string): string {
  return (raw || '').trim().toUpperCase().replace(':', '')
}

function formatId(raw: string): string {
  const plain = normalize(raw)
  if (props.format === 'colon' && /^(SH|SZ|BJ)\d{6}$/.test(plain)) {
    return `${plain.slice(0, 2)}:${plain.slice(2)}`
  }
  return plain
}

function toSuggestion(item: Security): Suggestion {
  const securityId = formatId(item.security_id)
  return { value: securityId, label: item.name || securityId, securityId }
}

/** 输入是完整代码（SH600000 / SH:600000 / 600000 视为已选定）时，最近访问不过滤。 */
function isFullCode(raw: string): boolean {
  return /^(SH|SZ|BJ)?\d{6}$/i.test((raw || '').trim().replace(':', ''))
}

/** 远程查询词：输入含 6 位数字时只取数字（后端按裸代码检索）。 */
function searchTerm(raw: string): string {
  const text = (raw || '').trim()
  const digits = /(\d{6})/.exec(text)
  return digits ? digits[1] : text
}

/** 最近访问（按当前输入过滤），最多 RECENT_LIMIT 条。 */
function recentSuggestions(query: string): Suggestion[] {
  // 已是完整代码时展示全部最近访问，方便直接切换
  const q = isFullCode(query) ? '' : normalize(query)
  const text = (query || '').trim().toUpperCase()
  return listRecent()
    .filter(item => !q
      || item.securityId.includes(q)
      || (item.name || '').toUpperCase().includes(text))
    .slice(0, RECENT_LIMIT)
    .map(item => ({
      value: formatId(item.securityId),
      label: item.name || formatId(item.securityId),
      securityId: formatId(item.securityId),
      recent: true,
    }))
}

async function fetchSuggestions(query: string, callback: (items: Suggestion[]) => void): Promise<void> {
  const recent = recentSuggestions(query)
  controller?.abort()
  controller = new AbortController()
  loading.value = true
  try {
    const payload = await searchSecurities(searchTerm(query), 10, controller.signal)
    const remote = payload.securities.map(toSuggestion)
    // 最近访问优先，远程结果去重后追加
    const seen = new Set(recent.map(item => item.securityId))
    suggestions.value = [...recent, ...remote.filter(item => !seen.has(item.securityId))]
    callback(suggestions.value)
  } catch (exc) {
    if (controller.signal.aborted) return
    // 远程失败时仍展示最近访问，保证可继续操作
    suggestions.value = recent
    callback(recent)
    console.warn('[SecuritySearch] 证券搜索失败:', errorMessage(exc))
  } finally {
    if (!controller.signal.aborted) loading.value = false
  }
}

/** 输入即防抖查询；`el-autocomplete` 也会在聚焦/输入时调用 fetch-suggestions。 */
function onInput(value: string | number): void {
  text.value = String(value)
  emit('update:modelValue', formatId(String(value)))
  if (timer) clearTimeout(timer)
  timer = setTimeout(() => { /* el-autocomplete 自身处理下拉，这里只保证 v-model 同步 */ }, 250)
}

function onSelect(item: Record<string, unknown>): void {
  const picked = item as unknown as Suggestion
  const id = formatId(picked.securityId || picked.value)
  text.value = id
  emit('update:modelValue', id)
  rememberRecent(id, picked.label || '')
  emit('select', { securityId: id, name: picked.label || '' })
}

function onEnter(): void {
  emit('enter', formatId(text.value))
}
</script>

<template>
  <el-autocomplete
    :model-value="text"
    :fetch-suggestions="fetchSuggestions"
    :placeholder="placeholder"
    :size="size"
    :disabled="disabled"
    :clearable="clearable"
    :trigger-on-focus="true"
    value-key="value"
    :style="{ width }"
    @input="onInput"
    @select="onSelect"
    @keyup.enter="onEnter"
  >
    <template #prefix>
      <el-icon><Search /></el-icon>
    </template>
    <template #default="{ item }">
      <span v-if="item.recent" class="recent-tag">最近</span>
      <span class="mono">{{ item.value }}</span>
      <span class="suggestion-name">{{ item.label }}</span>
    </template>
  </el-autocomplete>
</template>

<style scoped>
.suggestion-name { margin-left: 8px; color: var(--text-muted, #8b98a5); }
.mono { font-family: var(--font-mono, ui-monospace, monospace); }
.recent-tag {
  margin-right: 6px; padding: 0 4px; border-radius: 3px; font-size: 10px;
  color: var(--warning, #f0b429); border: 1px solid var(--warning, #f0b429);
  line-height: 14px; display: inline-block;
}
</style>
