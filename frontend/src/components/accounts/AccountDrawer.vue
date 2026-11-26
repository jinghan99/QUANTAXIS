<script setup lang="ts">
import { computed, reactive, ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import StatCard from '../../shared/components/StatCard.vue'
import LineChart from '../../shared/components/LineChart.vue'
import StateBlock from '../../shared/components/StateBlock.vue'
import StatusTag from '../../shared/components/StatusTag.vue'
import SecurityTag from '../../shared/components/SecurityTag.vue'
import {
  accountAssets, accountMonthProfit, accountTrades, addFunds, closePosition,
  getDeskAccount, openPosition,
  type AccountModel, type AccountTrade, type DeskAccountDetail, type DeskPosition,
} from '../../api/accounts'
import { searchSecurities, type Security } from '../../api/market'
import { errorMessage } from '../../shared/api/client'
import { equityMetrics } from '../../shared/utils/metrics'
import { changeClass, formatDate, formatDateTime, formatNumber, formatPercent } from '../../shared/utils/format'

const props = withDefaults(defineProps<{
  modelValue: boolean
  cookie: string
  model: AccountModel
  initialTab?: string
}>(), { initialTab: 'assets' })
const emit = defineEmits<{ 'update:modelValue': [boolean] }>()

const detail = ref<DeskAccountDetail | null>(null)
const assets = ref<Record<string, number>>({})
const months = ref<Record<string, number>>({})
const trades = ref<AccountTrade[]>([])
const loading = ref(false)
const loaded = ref(false)
const error = ref<string | null>(null)
const tab = ref('assets')
const busy = ref(false)
const loadedKey = ref('')
const funds = reactive({ amount: '10000', note: '手工资金调整' })
const position = reactive({ security_id: '', quantity: 100, price: '', note: '手工建仓' })

const equityPoints = computed(() => Object.entries(assets.value)
  .sort(([a], [b]) => a.localeCompare(b))
  .map(([time, value]) => ({ time: formatDate(time), value }))
  .filter(point => point.time !== '—'))
const metrics = computed(() => equityMetrics(equityPoints.value.map(point => point.value)))
const monthRows = computed(() => Object.entries(months.value)
  .sort(([a], [b]) => a.localeCompare(b))
  .map(([month, profit]) => ({ month: formatDate(month), profit })))
const positions = computed<DeskPosition[]>(() => detail.value?.positions ?? [])
const operations = computed(() => detail.value?.operations ?? [])
const cash = computed(() => Number(detail.value?.cash ?? 0))
const marketValue = computed(() => positions.value.reduce((sum, row) => sum + Number(row.market_value ?? 0), 0))
const operationLabels: Record<string, string> = {
  deposit: '入金', withdraw: '出金', position_open: '买入建仓', position_close: '平仓',
  position_import: '期初导入',
}

function operationLabel(kind: unknown): string {
  return operationLabels[String(kind ?? '')] ?? String(kind ?? '—')
}

const positionColumns = computed(() => {
  const first = positions.value[0]
  if (!first) return []
  return [
    { key: 'quantity', label: '数量', decimals: 0 },
    { key: 'average_price', label: '成本价', decimals: 3 },
    { key: 'last_price', label: '最新价', decimals: 3 },
    { key: 'market_value', label: '市值', decimals: 2 },
    { key: 'float_profit', label: '浮动盈亏', decimals: 2 },
  ].filter(column => first[column.key] !== undefined)
})

async function load(): Promise<void> {
  if (!props.cookie) return
  const key = `${props.model}|${props.cookie}`
  loadedKey.value = key
  loading.value = true
  loaded.value = false
  error.value = null
  assets.value = {}
  months.value = {}
  trades.value = []
  detail.value = null
  const failures: string[] = []
  try {
    const [detailResult, assetResult, monthResult, tradeResult] = await Promise.allSettled([
      getDeskAccount(props.cookie, props.model), accountAssets(props.cookie),
      accountMonthProfit(props.cookie), accountTrades(props.cookie),
    ])
    if (loadedKey.value !== key) return
    if (detailResult.status === 'fulfilled') detail.value = detailResult.value
    else failures.push(`账户：${errorMessage(detailResult.reason)}`)
    if (assetResult.status === 'fulfilled') assets.value = assetResult.value
    else failures.push(`资产曲线：${errorMessage(assetResult.reason)}`)
    if (monthResult.status === 'fulfilled') months.value = monthResult.value
    if (tradeResult.status === 'fulfilled') trades.value = tradeResult.value
    else failures.push(`成交明细：${errorMessage(tradeResult.reason)}`)
    if (failures.length) error.value = failures.join('；')
    loaded.value = true
  } finally {
    if (loadedKey.value === key) loading.value = false
  }
}

function fetchSuggestions(query: string, callback: (items: Array<Record<string, string>>) => void): void {
  void (async () => {
    try {
      const payload = await searchSecurities(query.trim(), 8)
      callback(payload.securities.map((item: Security) => ({
        value: item.security_id, label: item.name || item.security_id,
      })))
    } catch {
      callback([])
    }
  })()
}

async function adjustFunds(sign: 1 | -1): Promise<void> {
  const amount = Number(funds.amount)
  if (!Number.isFinite(amount) || amount <= 0) {
    ElMessage.warning('请输入正数金额。')
    return
  }
  busy.value = true
  try {
    await addFunds(props.cookie, {
      model: props.model, amount: String(sign * amount), note: funds.note,
    })
    ElMessage.success(sign > 0 ? '入金已记账。' : '出金已记账。')
    await load()
  } catch (cause) {
    ElMessage.error(errorMessage(cause))
  } finally {
    busy.value = false
  }
}

async function addPosition(): Promise<void> {
  if (!/^(SH|SZ|BJ):[0-9]{6}$/.test(position.security_id.trim())) {
    ElMessage.warning('证券代码需为 SH/SZ/BJ:NNNNNN。')
    return
  }
  busy.value = true
  try {
    await openPosition(props.cookie, {
      model: props.model, security_id: position.security_id.trim(),
      quantity: Number(position.quantity), price: position.price, note: position.note,
    })
    ElMessage.success('持仓已记账。')
    position.price = ''
    await load()
  } catch (cause) {
    ElMessage.error(errorMessage(cause))
  } finally {
    busy.value = false
  }
}

async function removePosition(row: DeskPosition): Promise<void> {
  const securityId = String(row.security_id ?? row.instrument_id ?? '')
  try {
    await ElMessageBox.confirm(`按最新价平掉 ${securityId} 的手工持仓？`, '确认', { type: 'warning' })
  } catch {
    return
  }
  busy.value = true
  try {
    await closePosition(props.cookie, props.model, securityId)
    ElMessage.success('持仓已平仓。')
    await load()
  } catch (cause) {
    ElMessage.error(errorMessage(cause))
  } finally {
    busy.value = false
  }
}

watch(() => [props.modelValue, props.cookie, props.model], ([open]) => {
  if (!open || !props.cookie) return
  tab.value = props.initialTab || 'assets'
  if (loadedKey.value !== `${props.model}|${props.cookie}`) void load()
})
</script>

<template>
  <el-drawer
    :model-value="modelValue" direction="rtl" size="820px" class="account-drawer"
    @update:model-value="value => emit('update:modelValue', value)"
  >
    <template #header>
      <div class="drawer-title">
        <div>
          <span class="eyebrow">账户管理 · {{ model === 'backtest' ? '回测' : '实时' }}</span>
          <h2 class="mono">{{ cookie || '—' }}</h2>
        </div>
        <div class="row">
          <StatusTag :status="loaded ? 'ready' : loading ? 'running' : 'unavailable'"
                     :label="loaded ? '已加载' : loading ? '加载中' : '待加载'" />
          <el-button size="small" :loading="loading" @click="load">重新加载</el-button>
        </div>
      </div>
    </template>

    <div class="drawer-body">
      <el-alert v-if="error" type="warning" :closable="false" show-icon :title="error" class="drawer-alert" />

      <div v-if="loading" class="drawer-loading"><StateBlock state="loading" /></div>
      <template v-else>
        <div class="grid grid-4 drawer-metrics">
          <StatCard label="可用现金" :value="formatNumber(cash, 2)" tone="primary" />
          <StatCard label="持仓市值" :value="formatNumber(marketValue, 2)" tone="info" />
          <StatCard label="区间收益" :value="formatPercent(metrics.returnRatio)"
                    :tone="changeClass(metrics.returnRatio) === 'up' ? 'up' : 'down'" />
          <StatCard label="最大回撤" :value="formatPercent(metrics.maxDrawdown)" tone="warning" />
        </div>

        <div class="panel fund-panel">
          <div class="panel-head"><h3 class="panel-title">资金调整</h3></div>
          <div class="panel-body fund-form">
            <el-input v-model="funds.amount" size="small" placeholder="金额" style="width: 140px">
              <template #prefix>¥</template>
            </el-input>
            <el-input v-model="funds.note" size="small" placeholder="备注" style="width: 200px" />
            <el-button size="small" type="primary" :loading="busy" @click="adjustFunds(1)">入金</el-button>
            <el-button size="small" type="danger" plain :loading="busy" @click="adjustFunds(-1)">出金</el-button>
            <span class="muted fund-hint">手工记账，不是真实银证转账；余额 = 现金 + 持仓市值。</span>
          </div>
        </div>

        <el-tabs v-model="tab" class="drawer-tabs">
          <el-tab-pane label="资产曲线" name="assets">
            <div class="panel">
              <div class="panel-body">
                <StateBlock :state="equityPoints.length ? 'ready' : 'empty'" message="该账户暂无资产记录">
                  <LineChart :points="equityPoints" :height="240" />
                </StateBlock>
              </div>
            </div>
            <div class="panel month-panel">
              <div class="panel-head"><h3 class="panel-title">月度盈亏</h3></div>
              <div class="panel-body flush">
                <el-table :data="monthRows" size="small" max-height="220">
                  <el-table-column prop="month" label="月份" min-width="120" />
                  <el-table-column label="盈亏" align="right" min-width="120">
                    <template #default="{ row }">
                      <span class="mono" :class="changeClass(row.profit)">{{ formatNumber(row.profit, 2) }}</span>
                    </template>
                  </el-table-column>
                </el-table>
              </div>
            </div>
          </el-tab-pane>

          <el-tab-pane :label="`持仓管理 (${positions.length})`" name="positions">
            <div class="panel position-panel">
              <div class="panel-body position-form">
                <el-autocomplete v-model="position.security_id" :fetch-suggestions="fetchSuggestions"
                                 value-key="value" size="small" placeholder="SH:600000" style="width: 170px" />
                <el-input-number v-model="position.quantity" :min="1" :step="100" size="small"
                                 controls-position="right" style="width: 120px" />
                <el-input v-model="position.price" size="small" placeholder="价格" style="width: 100px" />
                <el-button size="small" type="primary" :loading="busy" @click="addPosition">买入 / 建仓</el-button>
                <span class="muted fund-hint">按价格从可用现金扣减；平仓按最新价回补现金。</span>
              </div>
              <StateBlock :state="positions.length ? 'ready' : 'empty'" message="暂无持仓">
                <el-table :data="positions" size="small" max-height="320">
                  <el-table-column label="证券" min-width="180">
                    <template #default="{ row }">
                      <SecurityTag :security-id="String(row.security_id ?? row.instrument_id ?? '')"
                                   :name="String(row.name ?? '')" />
                    </template>
                  </el-table-column>
                  <el-table-column v-for="column in positionColumns"
                                   :key="column.key" :prop="column.key" :label="column.label" min-width="100">
                    <template #default="{ row }">
                      <span class="mono"
                            :class="column.key === 'float_profit' ? changeClass(row[column.key]) : ''">
                        {{ formatNumber(row[column.key], column.decimals) }}
                      </span>
                    </template>
                  </el-table-column>
                  <el-table-column label="操作" width="90">
                    <template #default="{ row }">
                      <el-button size="small" text type="danger" @click="removePosition(row)">平仓</el-button>
                    </template>
                  </el-table-column>
                </el-table>
              </StateBlock>
            </div>
          </el-tab-pane>

          <el-tab-pane :label="`成交明细 (${trades.length})`" name="trades">
            <div class="panel">
              <StateBlock :state="trades.length ? 'ready' : 'empty'" message="该账户暂无成交记录">
                <el-table :data="trades" size="small" max-height="360">
                  <el-table-column prop="datetime" label="时间" min-width="150" />
                  <el-table-column prop="code" label="代码" min-width="90" />
                  <el-table-column label="方向" min-width="70">
                    <template #default="{ row }">
                      <span :class="row.direction === 'BUY' ? 'up' : 'down'">{{ row.direction }}</span>
                    </template>
                  </el-table-column>
                  <el-table-column prop="offset" label="开平" min-width="70" />
                  <el-table-column label="价格" align="right" min-width="90">
                    <template #default="{ row }">{{ formatNumber(row.price, 3) }}</template>
                  </el-table-column>
                  <el-table-column label="数量" align="right" min-width="80">
                    <template #default="{ row }">{{ formatNumber(row.volume, 0) }}</template>
                  </el-table-column>
                  <el-table-column label="手续费" align="right" min-width="90">
                    <template #default="{ row }">{{ formatNumber(row.commission, 2) }}</template>
                  </el-table-column>
                </el-table>
              </StateBlock>
            </div>
          </el-tab-pane>

          <el-tab-pane :label="`操作记录 (${operations.length})`" name="operations">
            <StateBlock :state="operations.length ? 'ready' : 'empty'" message="暂无资金或持仓操作">
              <el-table :data="operations" size="small" max-height="360">
                <el-table-column label="类型" min-width="110">
                  <template #default="{ row }">{{ operationLabel(row.kind) }}</template>
                </el-table-column>
                <el-table-column label="金额" align="right" min-width="110">
                  <template #default="{ row }">{{ formatNumber(row.amount, 2) }}</template>
                </el-table-column>
                <el-table-column label="操作后权益" align="right" min-width="120">
                  <template #default="{ row }">{{ formatNumber(row.balance_after, 2) }}</template>
                </el-table-column>
                <el-table-column prop="note" label="备注" min-width="160" />
                <el-table-column label="时间" min-width="160">
                  <template #default="{ row }">{{ formatDateTime(row.created_at) }}</template>
                </el-table-column>
              </el-table>
            </StateBlock>
          </el-tab-pane>
        </el-tabs>

        <p class="drawer-note muted">
          数据来自 QIFI 集合与手工记账操作；不连接交易网关，不产生真实委托。
        </p>
      </template>
    </div>
  </el-drawer>
</template>

<style scoped>
.drawer-title {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  width: 100%;
}

.drawer-title h2 {
  margin: 4px 0 0;
  font-size: 18px;
  color: var(--text-primary);
}

.drawer-body {
  padding: 16px;
  display: flex;
  flex-direction: column;
  gap: 14px;
}

.drawer-alert {
  margin-bottom: 2px;
}

.drawer-metrics {
  gap: 10px;
}

.drawer-tabs :deep(.el-tabs__header) {
  margin-bottom: 12px;
}

.month-panel {
  margin-top: 12px;
}

.fund-form,
.position-form {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: wrap;
}

.fund-hint {
  font-size: 11px;
}

.position-panel .el-table {
  margin-top: 10px;
}

.drawer-note {
  font-size: 11px;
  margin: 0;
}

@media (max-width: 640px) {
  .drawer-title {
    align-items: flex-start;
    flex-direction: column;
  }

  .drawer-body {
    padding: 12px;
  }
}
</style>
