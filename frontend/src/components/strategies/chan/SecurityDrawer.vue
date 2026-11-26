<script setup lang="ts">
/**
 * 「更多」抽屉：热门 / 自选关注 / 当前持仓，点击任一项即切换标的并重绘。
 *
 * 三个 Tab 的数据来源不同，必须各自显示状态：
 * - 热门：`/chan/hot`（服务端扫描，可能 warming/degraded）
 * - 自选：`/chan/watchlist`（新集合 chan_watchlist，用户点击写入）
 * - 持仓：`/desk/accounts` + 明细（只读；账户为回测/模拟账户）
 */
import { computed } from 'vue'
import type { ChanHot, ChanWatchItem } from '../../../api/strategies/chan'
import type { VpaHotSecurity } from '../../../api/strategies/vpa'
import type { DeskPosition } from '../../../api/accounts'

const props = defineProps<{
  modelValue: boolean
  vpaHot: VpaHotSecurity[]
  vpaHotLoading: boolean
  vpaHotError: string | null
  hot: ChanHot | null
  hotLoading: boolean
  hotError: string | null
  watchlist: ChanWatchItem[]
  watchLoading: boolean
  watchError: string | null
  positions: DeskPosition[]
  positionLoading: boolean
  positionError: string | null
  activeSecurity: string
}>()

const emit = defineEmits<{
  'update:modelValue': [value: boolean]
  select: [securityId: string]
  remove: [securityId: string]
  refresh: []
}>()

const TYPE_LABEL: Record<string, string> = { B1: '一买', B2: '二买', B3: '三买' }

const hotItems = computed(() => props.hot?.items || [])
const vpaItems = computed(() => (props.vpaHot || []).slice(0, 40))

function vpaId(item: VpaHotSecurity): string {
  return String(item.security_id || '').replace(':', '')
}

function posId(p: DeskPosition): string {
  const raw = String(p.security_id || p.instrument_id || p.code || '')
  const market = String(p.market || '')
  if (raw.includes(':')) return raw.replace(':', '')
  if (market && raw) return `${market}${raw}`
  return raw
}

function close(): void {
  emit('update:modelValue', false)
}

function pick(securityId: string): void {
  emit('select', securityId)
}
</script>

<template>
  <el-drawer :model-value="modelValue" title="股票快捷入口" size="440px"
             @update:model-value="v => emit('update:modelValue', v)">
    <el-tabs stretch>
      <el-tab-pane :label="`热门 ${vpaItems.length}`">
        <el-alert v-if="vpaHotError" type="error" :closable="false" :title="vpaHotError" />
        <el-empty v-else-if="!vpaItems.length && !vpaHotLoading" description="暂无持仓或查看记录" />
        <ul v-else class="pick-list" v-loading="vpaHotLoading">
          <li v-for="item in vpaItems" :key="item.security_id">
            <button type="button" class="pick" :class="{ active: vpaId(item) === activeSecurity }"
                    @click="pick(vpaId(item))">
              <span class="mono">{{ vpaId(item) }}</span>
              <span>{{ item.name || '——' }}</span>
              <span class="muted">{{ item.position_operations }} 次持仓</span>
              <span class="muted">{{ item.views }} 次查看</span>
              <span class="muted">{{ item.latest_date || '—' }}</span>
            </button>
          </li>
        </ul>
        <p class="muted footnote">口径：近 90 天持仓与查看记录（与 VPA 共用），不是推荐</p>
      </el-tab-pane>

      <el-tab-pane :label="`缠论信号 ${hotItems.length}`">
        <div class="drawer-actions">
          <el-button size="small" :loading="hotLoading" @click="emit('refresh')">重新扫描</el-button>
          <span v-if="hot" class="muted">
            成交额前 {{ hot.meta.scope.requested }} 只 · 覆盖 {{ hot.meta.covered }} · 耗时 {{ hot.meta.elapsed_ms }}ms
          </span>
        </div>
        <el-alert v-if="hotError" type="error" :closable="false" :title="hotError" />
        <el-alert v-else-if="hot?.meta.state === 'warming'" type="warning" :closable="false"
                  title="首次扫描尚未完成，请稍后重试（结果会缓存 15 分钟）" />
        <el-empty v-else-if="!hotItems.length" description="最近窗口内没有确认的买点" />
        <ul v-else class="pick-list">
          <li v-for="item in hotItems" :key="item.security_id">
            <button type="button" class="pick" :class="{ active: item.security_id === activeSecurity }"
                    @click="pick(item.security_id)">
              <span class="mono">{{ item.security_id }}</span>
              <span>{{ item.name || '——' }}</span>
              <span class="muted">{{ TYPE_LABEL[item.signal_type] || item.signal_type }}</span>
              <span class="mono muted">{{ item.strength.toFixed(2) }}</span>
              <span class="muted">{{ item.dt_confirm.slice(0, 10) }}</span>
            </button>
          </li>
        </ul>
        <p v-if="hot" class="muted footnote">{{ (hot.meta.notes || []).join('；') }}</p>
      </el-tab-pane>

      <el-tab-pane :label="`自选 ${watchlist.length}`">
        <el-alert v-if="watchError" type="error" :closable="false" :title="watchError" />
        <el-empty v-else-if="!watchlist.length" description="还没有加自选；在图上看中后再点「加自选」" />
        <ul v-else class="pick-list">
          <li v-for="item in watchlist" :key="item.security_id">
            <button type="button" class="pick" :class="{ active: item.security_id === activeSecurity }"
                    @click="pick(item.security_id)">
              <span class="mono">{{ item.security_id }}</span>
              <span>{{ item.name || '——' }}</span>
              <span class="muted">{{ item.note || '无备注' }}</span>
              <span class="muted">{{ item.updated_at.slice(0, 10) }}</span>
            </button>
            <el-button link size="small" @click="emit('remove', item.security_id)">移除</el-button>
          </li>
        </ul>
      </el-tab-pane>

      <el-tab-pane :label="`持仓 ${positions.length}`">
        <el-alert v-if="positionError" type="error" :closable="false" :title="positionError" />
        <el-empty v-else-if="!positionLoading && !positions.length" description="账户当前无持仓" />
        <ul v-else class="pick-list" v-loading="positionLoading">
          <li v-for="(p, i) in positions" :key="`${posId(p)}-${i}`">
            <button type="button" class="pick" :class="{ active: posId(p) === activeSecurity }"
                    @click="pick(posId(p))">
              <span class="mono">{{ posId(p) }}</span>
              <span>{{ p.name || '——' }}</span>
              <span class="mono muted">{{ p.quantity ?? '—' }} 股</span>
              <span class="mono" :class="Number(p.float_profit || 0) >= 0 ? 'up' : 'down'">
                {{ p.float_profit == null ? '—' : Number(p.float_profit).toFixed(2) }}
              </span>
            </button>
          </li>
        </ul>
      </el-tab-pane>
    </el-tabs>
    <template #footer>
      <el-button @click="close">关闭</el-button>
    </template>
  </el-drawer>
</template>

<style scoped>
.drawer-actions { display: flex; align-items: center; gap: 10px; margin-bottom: 8px; }
.pick-list { list-style: none; margin: 8px 0 0; padding: 0; display: flex; flex-direction: column; gap: 4px; }
.pick-list li { display: flex; align-items: center; gap: 6px; }
.pick {
  flex: 1; display: grid; grid-template-columns: 74px 1fr auto auto auto; gap: 8px;
  align-items: center; padding: 6px 8px; border: 1px solid transparent; border-radius: 6px;
  background: var(--bg-elevated, #1b2430); color: inherit; text-align: left; cursor: pointer;
  font-size: 12px;
}
.pick:hover { border-color: var(--border-strong, #2c3a4a); }
.pick.active { border-color: var(--primary, #4b8bf5); }
.muted { color: var(--text-muted, #8b98a5); }
.up { color: var(--up, #e05252); }
.down { color: var(--down, #3aa76d); }
.footnote { margin: 10px 0 0; font-size: 11px; }
</style>
