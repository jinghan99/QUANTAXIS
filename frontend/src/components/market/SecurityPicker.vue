<script setup lang="ts">
import { ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import AppIcon from '../../shared/components/AppIcon.vue'
import StateBlock from '../../shared/components/StateBlock.vue'
import { searchSecurities, type Security } from '../../api/market'
import { errorMessage } from '../../shared/api/client'

const props = defineProps<{ modelValue: boolean }>()
const emit = defineEmits<{ 'update:modelValue': [boolean]; select: [Security] }>()

const query = ref('')
const results = ref<Security[]>([])
const loading = ref(false)
const error = ref<string | null>(null)
let controller: AbortController | null = null

async function search(): Promise<void> {
  controller?.abort()
  controller = new AbortController()
  loading.value = true
  error.value = null
  try {
    const payload = await searchSecurities(query.value.trim(), 50, controller.signal)
    results.value = payload.securities
  } catch (cause) {
    if (controller.signal.aborted) return
    error.value = errorMessage(cause)
    ElMessage.error(error.value)
  } finally {
    if (!controller.signal.aborted) loading.value = false
  }
}

function choose(security: Security): void {
  emit('select', security)
  emit('update:modelValue', false)
}

watch(() => props.modelValue, open => {
  if (open && !results.value.length) void search()
})
</script>

<template>
  <el-drawer
    :model-value="modelValue" title="选择证券" direction="rtl" size="420px"
    @update:model-value="value => emit('update:modelValue', value)"
  >
    <div class="picker">
      <div class="picker-search">
        <el-input
          v-model="query" placeholder="输入代码或名称，如 000001 / 平安"
          clearable @keyup.enter="search"
        >
          <template #prefix><AppIcon name="search" :size="15" /></template>
        </el-input>
        <el-button type="primary" :loading="loading" @click="search">搜索</el-button>
      </div>

      <StateBlock
        class="picker-state"
        :state="loading ? 'loading' : error ? 'error' : results.length ? 'ready' : 'empty'"
        :message="error || '没有匹配的证券；请先在采集任务中获取证券列表'"
        compact @retry="search"
      >
        <ul class="picker-list">
          <li v-for="item in results" :key="item.security_id">
            <button type="button" class="picker-item" @click="choose(item)">
              <span class="picker-code mono">{{ item.security_id }}</span>
              <span class="picker-name">{{ item.name || '—' }}</span>
              <span class="picker-market">{{ item.market }}</span>
            </button>
          </li>
        </ul>
      </StateBlock>
    </div>
  </el-drawer>
</template>

<style scoped>
.picker {
  padding: 16px;
  display: flex;
  flex-direction: column;
  gap: 14px;
  height: 100%;
}

.picker-search {
  display: flex;
  gap: 8px;
}

.picker-state {
  flex: 1;
  min-height: 0;
  overflow: auto;
}

.picker-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 2px;
}

.picker-item {
  width: 100%;
  display: grid;
  grid-template-columns: 1fr auto auto;
  align-items: center;
  gap: 10px;
  padding: 9px 10px;
  background: transparent;
  border: 1px solid transparent;
  border-radius: var(--radius-sm);
  color: var(--text-secondary);
  cursor: pointer;
  text-align: left;
  transition: background var(--transition), border-color var(--transition);
}

.picker-item:hover {
  background: var(--color-primary-soft);
  border-color: var(--border-strong);
  color: var(--text-primary);
}

.picker-code {
  font-size: 13px;
}

.picker-name {
  font-size: 12px;
  color: var(--text-muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.picker-market {
  font-size: 10px;
  letter-spacing: 1px;
  color: var(--text-muted);
}
</style>
