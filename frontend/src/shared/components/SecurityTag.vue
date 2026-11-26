<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { getSecurityProfile, resolveSecurityName, type SecurityProfile } from '../../api/market'
import { errorMessage } from '../../shared/api/client'
import {
  changeClass, formatCompact, formatDateTime, formatNumber, formatSigned,
} from '../../shared/utils/format'

const props = withDefaults(defineProps<{
  securityId: string
  name?: string | null
  target?: 'market' | 'funnel'
  run?: string
  showName?: boolean
}>(), {
  name: null,
  target: 'market',
  run: '',
  showName: true,
})

const MARKET_LABELS: Record<string, string> = {
  SH: '上海证券交易所', SZ: '深圳证券交易所', BJ: '北京证券交易所',
}

const resolved = ref<string | null>(null)
const nameLoading = ref(false)
const profile = ref<SecurityProfile | null>(null)
const profileLoading = ref(false)
const profileError = ref<string | null>(null)

const valid = computed(() => /^(SH|SZ|BJ):[0-9]{6}$/.test(props.securityId))
const displayName = computed(() => props.name || resolved.value || profile.value?.name || '')
const namePlaceholder = computed(() => nameLoading.value ? '读取中…' : '名称未采集')
const marketLabel = computed(() => MARKET_LABELS[props.securityId.slice(0, 2)] || '—')
const to = computed(() => {
  if (props.target === 'funnel') {
    return {
      path: `/strategies/funnel/stocks/${props.securityId}`,
      query: props.run ? { run: props.run } : {},
    }
  }
  return { path: '/market/kline', query: { security: props.securityId } }
})

function quoteChange(value: number | null): string {
  return value === null ? '—' : `${formatSigned(value, 2)}%`
}

async function resolve(): Promise<void> {
  if (!props.showName || props.name || !valid.value) return
  nameLoading.value = true
  try {
    resolved.value = await resolveSecurityName(props.securityId)
  } finally {
    nameLoading.value = false
  }
}

async function loadProfile(): Promise<void> {
  if (!valid.value || profile.value || profileLoading.value) return
  profileLoading.value = true
  profileError.value = null
  try {
    const payload = await getSecurityProfile(props.securityId)
    profile.value = payload
    if (!resolved.value && payload.name) resolved.value = payload.name
  } catch (cause) {
    profileError.value = errorMessage(cause)
  } finally {
    profileLoading.value = false
  }
}

watch(() => [props.securityId, props.name], () => {
  resolved.value = null
  profile.value = null
  profileError.value = null
  void resolve()
}, { immediate: true })
</script>

<template>
  <el-popover v-if="valid" trigger="hover" placement="right-start" :width="300"
              popper-class="security-profile-popover">
    <template #reference>
      <router-link :to="to" class="security-tag" :title="`查看 ${securityId} 详情`"
                   @mouseenter="loadProfile" @focus="loadProfile">
        <span class="security-code mono">{{ securityId }}</span>
        <span v-if="showName" class="security-name" :class="{ 'is-missing': !displayName }">
          {{ displayName || namePlaceholder }}
        </span>
      </router-link>
    </template>

    <div class="security-profile">
      <div class="profile-head">
        <strong>{{ profile?.name || displayName || '名称未采集' }}</strong>
        <span class="mono muted">{{ securityId }}</span>
      </div>

      <p v-if="profileLoading && !profile" class="muted profile-note">正在读取本地已采集信息…</p>
      <p v-else-if="profileError" class="profile-note is-error">简介不可用：{{ profileError }}</p>
      <template v-else-if="profile">
        <dl class="profile-grid">
          <dt>市场</dt>
          <dd>{{ MARKET_LABELS[profile.market] || marketLabel }}</dd>
          <dt>行业</dt>
          <dd>
            <template v-if="profile.industry">
              {{ profile.industry.board_name }}
              <span class="muted">· {{ profile.industry.as_of_date }} · {{ profile.industry.source || '来源未记录' }}</span>
            </template>
            <span v-else class="muted">未采集</span>
          </dd>
          <dt>最新日线</dt>
          <dd>
            <template v-if="profile.quote">
              <span class="mono">{{ profile.quote.date || '—' }}</span>
              <template v-if="profile.quote.suspended">
                <span class="muted"> 停牌/无成交</span>
              </template>
              <template v-else>
                <span class="mono"> 收盘 {{ formatNumber(profile.quote.close, 2) }}</span>
                <span class="mono" :class="changeClass(profile.quote.change_pct)">
                  {{ quoteChange(profile.quote.change_pct) }}
                </span>
                <span class="muted"> 成交 {{ formatCompact(profile.quote.amount) }}</span>
              </template>
            </template>
            <span v-else class="muted">未采集</span>
          </dd>
          <dt>前复权</dt>
          <dd>
            <template v-if="profile.qfq">
              <span class="mono">{{ profile.qfq.first_date || '—' }} → {{ profile.qfq.last_date || '—' }}</span>
              <span class="muted"> 锚点 {{ profile.qfq.anchor_date || '—' }}</span>
            </template>
            <span v-else class="muted">快照未采集</span>
          </dd>
          <dt>清单来源</dt>
          <dd>
            {{ profile.listing.source || '—' }}
            <span class="muted">· 更新 {{ formatDateTime(profile.listing.fetched_at) }}</span>
          </dd>
        </dl>
        <ul v-if="profile.notes.length" class="profile-notes">
          <li v-for="note in profile.notes" :key="note">{{ note }}</li>
        </ul>
        <p class="profile-foot muted">数据来自本地已采集行情，非实时报价。</p>
      </template>
    </div>
  </el-popover>
  <span v-else class="security-tag is-static mono">{{ securityId || '—' }}</span>
</template>

<style scoped>
.security-tag {
  display: inline-flex;
  align-items: baseline;
  gap: 6px;
  max-width: 100%;
  padding: 1px 7px;
  border: 1px solid var(--border-color);
  border-radius: var(--radius-sm);
  background: var(--bg-surface);
  color: var(--text-primary);
  line-height: 1.7;
  white-space: nowrap;
  transition: border-color var(--transition), background var(--transition);
}

.security-tag:hover {
  border-color: var(--color-primary);
  background: var(--color-primary-soft);
  text-decoration: none;
}

.security-code {
  font-size: 12px;
}

.security-name {
  font-size: 11px;
  color: var(--text-secondary);
  overflow: hidden;
  text-overflow: ellipsis;
}

.security-name.is-missing {
  color: var(--text-muted);
}

.security-tag.is-static {
  color: var(--text-muted);
  background: transparent;
}

.security-profile {
  display: flex;
  flex-direction: column;
  gap: 8px;
  font-size: 12px;
  line-height: 1.6;
}

.profile-head {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 8px;
}

.profile-head strong {
  font-size: 13px;
}

.profile-grid {
  display: grid;
  grid-template-columns: 56px minmax(0, 1fr);
  gap: 4px 8px;
  margin: 0;
}

.profile-grid dt {
  color: var(--text-muted);
}

.profile-grid dd {
  margin: 0;
  word-break: break-word;
}

.profile-note {
  margin: 0;
  font-size: 12px;
}

.profile-note.is-error {
  color: var(--color-danger, #f43f5e);
}

.profile-notes {
  margin: 0;
  padding-left: 16px;
  color: var(--text-secondary);
  font-size: 11px;
}

.profile-foot {
  margin: 0;
  font-size: 11px;
}
</style>
