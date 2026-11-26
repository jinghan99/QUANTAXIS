import { remove, post, request } from '../../shared/api/client'

export type AccountModel = 'backtest' | 'realtime'

export interface AccountTrade {
  datetime: string
  direction: string
  offset: string
  price: number
  volume: number
  commission: number
  code?: string
  instrument_id?: string
}

export type HoldingsRow = Record<string, unknown>

function modelPath(model: AccountModel): string {
  return model === 'backtest' ? '/qifis' : '/qifirealtime'
}

export async function listAccounts(model: AccountModel, signal?: AbortSignal): Promise<string[]> {
  const payload = await request<{ res: string[] }>(modelPath(model), { action: 'accountlist' }, { signal })
  return payload.res ?? []
}

export async function listPortfolios(model: AccountModel, signal?: AbortSignal): Promise<string[]> {
  const payload = await request<{ res: string[] }>(modelPath(model), { action: 'portfoliolist' }, { signal })
  return payload.res ?? []
}

export async function accountAssets(cookie: string, signal?: AbortSignal): Promise<Record<string, number>> {
  const payload = await request<{ res: Record<string, number> }>(
    '/qifi', { action: 'acchistory', account_cookie: cookie }, { signal },
  )
  return payload.res ?? {}
}

export async function accountMonthProfit(cookie: string, signal?: AbortSignal): Promise<Record<string, number>> {
  const payload = await request<{ res: Record<string, number> }>(
    '/qifi', { action: 'monthprofit', account_cookie: cookie }, { signal },
  )
  return payload.res ?? {}
}

export async function accountTrades(cookie: string, signal?: AbortSignal): Promise<AccountTrade[]> {
  const payload = await request<{ res: AccountTrade[] }>(
    '/qifi', { action: 'historytrade', account_cookie: cookie }, { signal },
  )
  return payload.res ?? []
}

export async function accountHoldings(
  cookie: string,
  tradingDay: string,
  signal?: AbortSignal,
): Promise<HoldingsRow[]> {
  const payload = await request<{ res: HoldingsRow[] }>(
    '/qifi', { action: 'holdingpanel', account_cookie: cookie, trading_day: tradingDay }, { signal },
  )
  return payload.res ?? []
}


export interface DeskAccountSummary {
  account_cookie: string
  portfolio?: string | null
  trading_day?: string | null
  balance?: number | null
  available?: number | null
  market_value?: number | null
  positions?: number
  source?: string
  updated_at?: string | null
}

export interface DeskPosition {
  security_id?: string
  instrument_id?: string
  code?: string
  market?: string
  name?: string
  quantity?: number
  average_price?: number
  last_price?: number
  market_value?: number
  float_profit?: number
  [key: string]: unknown
}

export interface DeskAccountDetail {
  account: DeskAccountSummary
  cash: number
  positions: DeskPosition[]
  operations: Array<Record<string, unknown>>
}

export async function listDeskAccounts(model: AccountModel, signal?: AbortSignal): Promise<DeskAccountSummary[]> {
  const payload = await request<{ items: DeskAccountSummary[] }>('/desk/accounts', { model }, { signal })
  return payload.items ?? []
}

export function createDeskAccount(
  body: { model: AccountModel; cookie: string; initial_cash: string; portfolio?: string },
  signal?: AbortSignal,
): Promise<DeskAccountSummary> {
  return post<DeskAccountSummary>('/desk/accounts', body, { signal, timeoutMs: 20000 })
}

export function getDeskAccount(cookie: string, model: AccountModel, signal?: AbortSignal): Promise<DeskAccountDetail> {
  return request<DeskAccountDetail>(`/desk/accounts/${encodeURIComponent(cookie)}`, { model }, { signal })
}

export function addFunds(
  cookie: string,
  body: { model: AccountModel; amount: string; note?: string },
  signal?: AbortSignal,
): Promise<Record<string, unknown>> {
  return post(`/desk/accounts/${encodeURIComponent(cookie)}/funds`, body, { signal, timeoutMs: 20000 })
}

export function openPosition(
  cookie: string,
  body: { model: AccountModel; security_id: string; quantity: number; price: string; note?: string },
  signal?: AbortSignal,
): Promise<Record<string, unknown>> {
  return post(`/desk/accounts/${encodeURIComponent(cookie)}/positions`, body, { signal, timeoutMs: 20000 })
}

export interface OpeningPositionInput {
  security_id: string
  quantity: number
  average_price: string
  last_price: string
}

export interface DeskImportResult {
  account_cookie: string
  cash: number
  balance: number
  market_value: number
  position_profit: number
  positions: number
}

export function importDeskPositions(
  cookie: string,
  body: {
    model: AccountModel
    cash: string
    positions: OpeningPositionInput[]
    portfolio?: string
    note?: string
  },
  signal?: AbortSignal,
): Promise<DeskImportResult> {
  return post<DeskImportResult>(`/desk/accounts/${encodeURIComponent(cookie)}/imports`, body,
    { signal, timeoutMs: 20000 })
}

export function closePosition(
  cookie: string,
  model: AccountModel,
  securityId: string,
  signal?: AbortSignal,
): Promise<Record<string, unknown>> {
  return remove(`/desk/accounts/${encodeURIComponent(cookie)}/positions/${encodeURIComponent(securityId)}?model=${model}`,
    { signal, timeoutMs: 20000 })
}


export interface PositionOperation {
  kind: 'position_open' | 'position_close' | string
  security_id: string
  quantity?: number | null
  price?: number | null
  amount?: number | null
  note?: string | null
  account_cookie?: string
  model?: string
  trading_day?: string | null
  created_at?: string | null
  [key: string]: unknown
}

export async function getPositionOperations(
  securityId: string,
  model?: AccountModel,
  signal?: AbortSignal,
): Promise<PositionOperation[]> {
  const payload = await request<{ items: PositionOperation[] }>(
    '/desk/positions/operations', { security_id: securityId, model }, { signal })
  return payload.items ?? []
}
