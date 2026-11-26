<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { ElMessage } from 'element-plus'
import PanelCard from '../../shared/components/PanelCard.vue'
import StatCard from '../../shared/components/StatCard.vue'
import AccountDrawer from '../../components/accounts/AccountDrawer.vue'
import StateBlock from '../../shared/components/StateBlock.vue'
import {
  createDeskAccount, importDeskPositions, listDeskAccounts, listPortfolios,
  type AccountModel, type DeskAccountSummary,
} from '../../api/accounts'
import { parseOpeningPositions } from '../../components/accounts/openingImport'
import { useAsync } from '../../shared/composables/useAsync'
import { errorMessage } from '../../shared/api/client'
import { formatNumber } from '../../shared/utils/format'

const route = useRoute()
const model = ref<AccountModel>('backtest')
const drawerOpen = ref(false)
const createOpen = ref(false)
const importOpen = ref(false)
const selected = ref('')
const creating = ref(false)
const importing = ref(false)
const form = reactive({ model: 'backtest' as AccountModel, cookie: '', initial_cash: '100000', portfolio: 'QAPaperTrade' })
const opening = reactive({
  model: 'realtime' as AccountModel, cookie: '', cash: '', positions: '', portfolio: 'QAPaperTrade',
})

const accounts = useAsync(signal => listDeskAccounts(model.value, signal))
const portfolios = useAsync(signal => listPortfolios(model.value, signal))

const rows = computed<DeskAccountSummary[]>(() => accounts.data.value ?? [])
const accountCount = computed(() => rows.value.length)
const portfolioCount = computed(() => (portfolios.data.value ?? []).length)
const totalBalance = computed(() => rows.value.reduce((sum, row) => sum + Number(row.balance ?? 0), 0))

function sourceLabel(value: unknown): string {
  if (value === 'desk_manual') return '手工建账'
  if (value === 'desk_import') return '期初导入'
  return String(value ?? '—')
}

function openAccount(cookie: string): void {
  selected.value = cookie
  drawerOpen.value = true
}

function reload(): void {
  void accounts.run()
  void portfolios.run()
}

async function create(): Promise<void> {
  if (!form.cookie.trim()) {
    ElMessage.warning('请填写账户标识。')
    return
  }
  creating.value = true
  try {
    const account = await createDeskAccount({
      model: form.model, cookie: form.cookie.trim(),
      initial_cash: form.initial_cash, portfolio: form.portfolio.trim() || 'QAPaperTrade',
    })
    ElMessage.success(`账户 ${account.account_cookie} 已创建。`)
    createOpen.value = false
    model.value = form.model
    reload()
  } catch (cause) {
    ElMessage.error(errorMessage(cause))
  } finally {
    creating.value = false
  }
}

async function importOpening(): Promise<void> {
  const cookie = opening.cookie.trim()
  if (!cookie) {
    ElMessage.warning('请填写账户标识。')
    return
  }
  if (!opening.cash.trim()) {
    ElMessage.warning('请填写可用现金。')
    return
  }
  const parsed = parseOpeningPositions(opening.positions)
  if (parsed.error) {
    ElMessage.warning(parsed.error)
    return
  }
  importing.value = true
  try {
    const result = await importDeskPositions(cookie, {
      model: opening.model, cash: opening.cash.trim(), positions: parsed.positions,
      portfolio: opening.portfolio.trim() || 'QAPaperTrade',
    })
    ElMessage.success(`已导入 ${result.positions} 只持仓，权益 ${formatNumber(result.balance, 2)}。`)
    importOpen.value = false
    model.value = opening.model
    selected.value = cookie
    drawerOpen.value = true
    reload()
  } catch (cause) {
    ElMessage.error(errorMessage(cause))
  } finally {
    importing.value = false
  }
}

function openImport(): void {
  opening.model = model.value
  importOpen.value = true
}

watch(model, reload)
onMounted(() => {
  const cookie = String(route.query.account ?? '')
  const requested = String(route.query.model ?? '')
  if ((requested === 'realtime' || requested === 'backtest') && requested !== model.value) {
    model.value = requested  // watch(model) 负责加载，避免首屏并发请求互相取消
  } else {
    reload()
  }
  if (cookie) {
    selected.value = cookie
    drawerOpen.value = true
  }
})
</script>

<template>
  <div class="page">
    <div class="spread accounts-head">
      <div>
        <span class="eyebrow">QIFI ACCOUNT WORKSPACE</span>
        <h1>账户分析</h1>
        <p class="muted">读取现有 QIFI 接口；支持手工建账、资金调整与持仓管理（研究记账，不是真实交易）。</p>
      </div>
      <div class="row">
        <el-radio-group v-model="model" size="small">
          <el-radio-button value="backtest">回测账户</el-radio-button>
          <el-radio-button value="realtime">实时账户</el-radio-button>
        </el-radio-group>
        <el-button size="small" type="primary" @click="createOpen = true">新建账户</el-button>
        <el-button size="small" @click="openImport">期初导入</el-button>
        <el-button size="small" :loading="accounts.loading.value || portfolios.loading.value" @click="reload">刷新</el-button>
      </div>
    </div>

    <div class="grid grid-3">
      <StatCard label="账户数量" :value="String(accountCount)" :loading="accounts.loading.value"
                :hint="model === 'backtest' ? 'quantaxis.history' : 'QAREALTIME.account'" tone="primary" />
      <StatCard label="账户总权益" :value="formatNumber(totalBalance, 2)" :loading="accounts.loading.value"
                hint="各账户 balance 合计" tone="info" />
      <StatCard label="组合数量" :value="String(portfolioCount)" :loading="portfolios.loading.value"
                hint="portfoliolist" />
    </div>

    <PanelCard title="账户列表" :subtitle="model === 'backtest' ? '回测账户' : '实时账户'"
               :loading="accounts.loading.value" :error="accounts.error.value" :empty="!rows.length"
               empty-text="暂无账户，点击「新建账户」创建" flush @retry="accounts.run">
      <template #extra>
        <span class="muted mono">{{ accountCount }} 个账户</span>
      </template>
      <div class="scroll-x">
        <table class="quant-table">
          <thead>
            <tr><th>账户标识</th><th>组合</th><th class="right">总权益</th><th class="right">可用资金</th>
              <th class="right">持仓数</th><th>交易日</th><th>来源</th><th>操作</th></tr>
          </thead>
          <tbody>
            <tr v-for="row in rows" :key="row.account_cookie">
              <td class="mono">{{ row.account_cookie }}</td>
              <td class="muted">{{ row.portfolio || '—' }}</td>
              <td class="mono right">{{ formatNumber(row.balance, 2) }}</td>
              <td class="mono right">{{ formatNumber(row.available, 2) }}</td>
              <td class="mono right">{{ row.positions ?? 0 }}</td>
              <td class="mono muted">{{ row.trading_day || '—' }}</td>
              <td class="muted">{{ sourceLabel(row.source) }}</td>
              <td>
                <el-button size="small" text type="primary" @click="openAccount(row.account_cookie)">管理</el-button>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </PanelCard>

    <PanelCard title="组合" subtitle="portfolio" :loading="portfolios.loading.value"
               :empty="!portfolioCount" empty-text="暂无组合">
      <div class="portfolio-list">
        <el-tag v-for="portfolio in portfolios.data.value ?? []" :key="portfolio"
                effect="plain" class="portfolio-tag">{{ portfolio }}</el-tag>
      </div>
    </PanelCard>

    <AccountDrawer v-model="drawerOpen" :cookie="selected" :model="model"
                   :initial-tab="String(route.query.tab ?? 'assets')" />

    <el-dialog v-model="importOpen" title="期初持仓导入（实盘快照）" width="560px">
      <el-form label-width="90px">
        <el-form-item label="账户类型">
          <el-radio-group v-model="opening.model" size="small">
            <el-radio-button value="realtime">实时账户</el-radio-button>
            <el-radio-button value="backtest">回测账户</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="账户标识">
          <el-input v-model="opening.cookie" placeholder="3..40 位字母、数字、_ 或 -" />
        </el-form-item>
        <el-form-item label="可用现金">
          <el-input v-model="opening.cash" placeholder="1557.98" />
        </el-form-item>
        <el-form-item label="持仓明细">
          <el-input v-model="opening.positions" type="textarea" :rows="5"
                    placeholder="每行：代码 数量 成本价 [现价]&#10;SH:601899 200 27.290 26.380&#10;SH:513100 300 2.349 2.230" />
        </el-form-item>
        <el-form-item label="组合">
          <el-input v-model="opening.portfolio" placeholder="QAPaperTrade" />
        </el-form-item>
      </el-form>
      <p class="muted dialog-note">
        现金与持仓按券商快照直接写入，不产生买卖流水；权益 = 可用现金 + 数量 × 现价，成本价与现价分开保存。
        期初导入账户可重复导入覆盖，其他来源的账户会被拒绝。
      </p>
      <template #footer>
        <el-button @click="importOpen = false">取消</el-button>
        <el-button type="primary" :loading="importing" @click="importOpening">导入持仓</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="createOpen" title="新建 QIFI 账户" width="480px">
      <el-form label-width="90px">
        <el-form-item label="账户类型">
          <el-radio-group v-model="form.model">
            <el-radio-button value="backtest">回测账户</el-radio-button>
            <el-radio-button value="realtime">实时账户</el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="账户标识">
          <el-input v-model="form.cookie" placeholder="3..40 位字母、数字、_ 或 -" />
        </el-form-item>
        <el-form-item label="初始资金">
          <el-input v-model="form.initial_cash" placeholder="100000" />
        </el-form-item>
        <el-form-item label="组合">
          <el-input v-model="form.portfolio" placeholder="QAPaperTrade" />
        </el-form-item>
      </el-form>
      <p class="muted dialog-note">账户写入现有 QIFI 集合；资金与持仓为研究记账，不代表真实成交或结算。</p>
      <template #footer>
        <el-button @click="createOpen = false">取消</el-button>
        <el-button type="primary" :loading="creating" @click="create">创建账户</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.accounts-head h1 {
  margin: 6px 0 6px;
  font-size: 24px;
}

.accounts-head p {
  margin: 0;
  font-size: 12px;
}

.right {
  text-align: right;
}

.portfolio-list {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.portfolio-tag {
  font-family: var(--font-mono);
}

.dialog-note {
  margin: 0;
  font-size: 11px;
  line-height: 1.7;
}

@media (max-width: 640px) {
  .accounts-head h1 {
    font-size: 20px;
  }
}
</style>
