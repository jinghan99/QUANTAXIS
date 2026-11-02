"use strict";
const $ = id => document.getElementById(id);
const state = {chart: null, defaults: null, dates: [], cursor: 0, playing: false, epoch: 0,
  snapshot: null, run: null, viewCount: 90, offset: 0, hover: null, drag: null, curve: []};
const labels = {
  bullish: "偏多", bearish: "偏空", range: "震荡", undetermined: "未确定", supported: "规则证据支持",
  limited: "证据有限", conflicting: "多空证据冲突", markup: "结构上升", markdown: "结构下降",
  accumulation_candidate: "潜在吸筹阶段", distribution_candidate: "潜在派筹阶段",
  observed: "已观察", pending: "待确认", confirmed: "已确认", failed: "失败 / 失效", expired: "已过期",
  queued: "排队中", running: "计算中", saving: "保存与读回", completed: "已完成", partial: "部分可用",
  unavailable: "不可用", unsupported: "暂不支持", cancelled: "已取消", ready: "就绪",
  upward_price_volume_confirmation: "上涨量价相互确认", downward_price_volume_confirmation: "下跌量价相互确认",
  low_volume_expansion: "缩量扩张异常", effort_without_progress: "高量低推进", high_volume_long_legged_doji: "高量长腿十字",
  lower_wick_rejection: "下影承接形态", upper_wick_rejection: "上影受阻形态",
  stopping_volume_bullish_candidate: "潜在放量止跌", stopping_volume_bearish_candidate: "潜在放量止涨",
  downtrend_climax_candidate: "下跌高潮候选", uptrend_climax_candidate: "上涨高潮候选",
  upward_breakout: "向上突破", downward_breakout: "向下突破", supply_test: "供给测试", demand_test: "需求测试",
  analysis_inputs: "分析输入校验", calendar_coverage: "交易日覆盖", historical_execution: "历史执行证据",
  research_persistence: "研究结果保存", available_unvalidated: "已提供，运行前仍须验证"
};
const name = value => labels[value] || value || "-";
const number = (value, digits = 2) => value !== null && value !== undefined && Number.isFinite(Number(value)) ? Number(value).toLocaleString("zh-CN", {minimumFractionDigits: digits, maximumFractionDigits: digits}) : "-";
const percent = value => value === null || value === undefined ? "-" : `${number(Number(value) * 100)}%`;

function notice(message, type = "") { $("notice").textContent = message; $("notice").className = `notice ${type}`; }
function badge(id, text, kind) { $(id).textContent = text; $(id).className = `badge ${kind}`; }
function baseRequest() {
  const payload = {security_id: $("security").value.trim(), start_date: $("start").value,
    end_date: $("end").value, mode: $("mode").value};
  if (state.snapshot) payload.snapshot_id = state.snapshot;
  return payload;
}
async function api(action, payload, acceptBusinessError = false) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 45000);
  try {
    const response = await fetch(`/vpa/api/${action}`, {method: payload === undefined ? "GET" : "POST",
      headers: payload === undefined ? {} : {"Content-Type": "application/json"},
      body: payload === undefined ? undefined : JSON.stringify(payload), signal: controller.signal});
    let result;
    try { result = await response.json(); } catch (_) { throw new Error(`HTTP ${response.status}：服务未返回 JSON，请检查代理及服务日志。`); }
    if (!response.ok && !(acceptBusinessError && response.status === 422)) {
      throw new Error(`HTTP ${response.status} · ${result.error || (result.errors || []).join("；") || result.status}`);
    }
    return result;
  } finally { clearTimeout(timer); }
}
function switchTab(tab) {
  document.querySelectorAll(".nav-item").forEach(item => item.classList.toggle("active", item.dataset.tab === tab));
  $("chartTab").hidden = tab === "backtest";
  $("replayTab").hidden = tab !== "replay";
  $("backtestTab").hidden = tab !== "backtest";
  requestAnimationFrame(() => { drawChart(); drawEquity(); });
}
document.querySelectorAll("[data-tab]").forEach(item => item.addEventListener("click", () => switchTab(item.dataset.tab)));

async function load(reset = true, cursorDate = null) {
  const epoch = ++state.epoch;
  $("load").disabled = true;
  if (reset) {
    state.snapshot = null; state.playing = false; $("play").textContent = "▶ 播放"; state.dates = [];
    state.curve = []; $("equityEmpty").hidden = false; drawEquity(); $("export").disabled = true;
    for (const id of ["totalReturn", "drawdown", "closedTrades", "fees"]) $(id).textContent = "-";
    $("trades").replaceChildren(emptyRow("当前证券尚无回测结果", 7));
  }
  state.chart = null; $("chartEmpty").hidden = false; drawChart();
  notice("正在读取真实行情、明确的复权快照及交易日历……");
  try {
    const payload = baseRequest();
    if (cursorDate) payload.cursor_date = cursorDate;
    const gatePayload = {...payload};
    if ($("tradeStart").value) gatePayload.trade_start = $("tradeStart").value;
    const [chart, gate] = await Promise.all([api("chart", payload, true), api("preflight", gatePayload, true)]);
    if (epoch !== state.epoch) return;
    if (!chart.bars) throw new Error(chart.error || "行情不可用");
    if (gate.snapshot_id && chart.snapshot_id !== gate.snapshot_id) throw new Error("请求期间行情快照发生变化，请重新加载。");
    state.chart = chart; state.snapshot = chart.snapshot_id; state.offset = 0;
    if (reset) {
      state.dates = chart.bars.map(bar => bar.date);
      state.cursor = state.dates.length - 1;
      const minimum = Math.min((state.defaults?.parameters.minimum_bars || 120) - 1, state.cursor);
      $("cursor").min = String(minimum); $("cursor").max = String(state.cursor);
      $("cursor").value = String(state.cursor); $("cursor").disabled = state.cursor < minimum;
      if (!$("tradeStart").value || $("tradeStart").value < state.dates[minimum]) $("tradeStart").value = state.dates[minimum] || "";
    }
    $("cursorLabel").textContent = cursorDate || chart.bars.at(-1)?.date || "-";
    renderChartResult(chart, gate); drawChart();
    badge("connectionBadge", "服务已连接", "good");
    notice(chart.status === "unavailable" ? `行情可展示，策略结论不可用：${(chart.analysis?.errors || []).join("；")}` :
      `${chart.security_id} · ${chart.bars.length} 根真实日线 · ${chart.historical_pit_verified ? "严格 PIT 输入校验通过" : "历史重建研究，未证明历史 PIT 可得性"}。图上价格为当前分析锚点下的前复权价。`,
      chart.status === "unavailable" ? "error" : "warning");
  } catch (error) {
    if (epoch !== state.epoch) return;
    badge("connectionBadge", "请求失败", "bad"); notice(String(error.message), "error");
    $("backtest").disabled = true; $("backtestGate").textContent = "输入请求失败，无法回测。";
    clearAnalysis();
  } finally { if (epoch === state.epoch) $("load").disabled = false; }
}

function clearAnalysis() {
  for (const id of ["bias", "stage", "relativeVolume", "barCount", "asOf"]) $(id).textContent = "-";
  $("events").replaceChildren(emptyRow("行情或策略结论不可用", 4));
  $("scenarios").replaceChildren(); $("outlookText").textContent = "没有可用的策略结论。";
  $("checks").replaceChildren(); $("eventCount").textContent = "0";
  badge("qualityBadge", "未核验", "bad");
  $("chartEmpty").hidden = false;
}
function emptyRow(text, columns) { const tr = document.createElement("tr"); const td = document.createElement("td"); td.colSpan = columns; td.className = "empty-cell"; td.textContent = text; tr.append(td); return tr; }
function textCell(row, value) { const td = document.createElement("td"); td.textContent = String(value ?? "-"); row.append(td); }
function renderChartResult(chart, gate) {
  const analysis = chart.analysis || {}, outlook = analysis.outlook || {}, features = analysis.features || {};
  $("chartEmpty").hidden = chart.bars.length > 0;
  $("chartTitle").textContent = `${chart.security_id} · 日线量价图谱`;
  $("basis").textContent = `前复权 / ${chart.bars.at(-1)?.date || "-"} 锚点 · 成交量单位：手`;
  $("bias").textContent = name(outlook.bias); $("stage").textContent = name(outlook.stage_hypothesis);
  $("strength").textContent = name(outlook.evidence_strength); $("relativeVolume").textContent = features.relative_volume == null ? "-" : `${number(features.relative_volume)}×`;
  $("barCount").textContent = String(chart.bars.length); $("asOf").textContent = `截至 ${chart.bars.at(-1)?.date || "-"}`;
  const events = analysis.events || []; $("eventCount").textContent = String(events.length);
  $("events").replaceChildren();
  for (const event of events.slice(-40).reverse()) {
    const tr = document.createElement("tr"); textCell(tr, event.observed_on); textCell(tr, name(event.kind));
    const td = document.createElement("td"), tag = document.createElement("span"); tag.textContent = name(event.status);
    tag.className = `badge ${event.status === "confirmed" ? "good" : event.status === "failed" ? "bad" : "neutral"}`;
    td.append(tag); tr.append(td); textCell(tr, event.confirmed_on); $("events").append(tr);
  }
  if (!events.length) $("events").append(emptyRow(analysis.status === "unavailable" ? "输入不足，未计算事件" : "当前窗口未识别到符合规则的事件", 4));
  $("outlookText").textContent = `当前倾向：${name(outlook.bias)}；阶段假设：${name(outlook.stage_hypothesis)}。${name(outlook.evidence_strength)}。${outlook.probability == null ? "暂无经过校准的上涨概率或预期收益。" : ""}`;
  renderScenarios(outlook.scenarios || {});
  badge("qualityBadge", name(gate.status), gate.analysis_ready ? "good" : "bad");
  $("checks").replaceChildren();
  for (const check of gate.checks || []) {
    const block = document.createElement("div"); block.className = "check-item";
    const line = document.createElement("div"), title = document.createElement("span"), status = document.createElement("span");
    title.textContent = name(check.component); status.textContent = name(check.status);
    status.className = `badge ${check.status === "ready" ? "good" : "warn"}`; line.append(title, status); block.append(line);
    if (check.reason) { const small = document.createElement("small"); small.textContent = check.reason; block.append(small); }
    if (check.missing_raw || check.unexpected_dates) { const details = document.createElement("details"), summary = document.createElement("summary"), pre = document.createElement("pre"); summary.textContent = "查看完整日期差异"; pre.textContent = JSON.stringify(check, null, 2); details.append(summary, pre); block.append(details); }
    $("checks").append(block);
  }
  const source = document.createElement("div"); source.className = "check-item";
  source.textContent = `快照：${chart.snapshot_id}\n抓取可得时间：${chart.available_at}`; source.style.whiteSpace = "pre-line"; $("checks").append(source);
  $("backtest").disabled = !gate.backtest_ready;
  $("backtestGate").textContent = gate.backtest_ready ? "存在执行证据，运行前将再次核验日期、单位与执行约束。" : "需要完整分析输入、研究保存能力和有来源的每日上市/ST/停牌/涨跌停/交易单位证据；当前不能生成回测收益。";
}
function renderScenarios(scenarios) {
  $("scenarios").replaceChildren();
  for (const key of ["bullish", "bearish", "range"]) {
    const item = scenarios[key], card = document.createElement("article"); card.className = "card scenario";
    const title = document.createElement("div"); title.className = "scenario-label"; title.textContent = `${name(key)}情景`;
    const strong = document.createElement("strong"), copy = document.createElement("p");
    if (!item || item.status === "unavailable") { strong.textContent = "参考结构不足"; copy.textContent = "已确认的支撑或阻力区域不足，不生成替代价格。"; }
    else if (key === "range") { strong.textContent = `${number(item.lower_boundary)} — ${number(item.upper_boundary)}`; copy.textContent = "当前结构参考区间；完成日线收盘越过任一边界后失效。"; }
    else { strong.textContent = `收盘 ${item.trigger.operator} ${number(item.trigger.price)}`; copy.textContent = `相对量至少 ${number(item.minimum_relative_volume)}×，仍需后续收盘确认。失效：收盘 ${item.invalidation.operator} ${number(item.invalidation.price)}。`; }
    card.append(title, strong, copy); $("scenarios").append(card);
  }
}

function prepareCanvas(canvas) {
  const rect = canvas.getBoundingClientRect(); if (!rect.width || !rect.height) return null;
  const dpr = window.devicePixelRatio || 1; canvas.width = Math.round(rect.width * dpr); canvas.height = Math.round(rect.height * dpr);
  const ctx = canvas.getContext("2d"); ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, rect.width, rect.height);
  return {ctx, width: rect.width, height: rect.height};
}
function drawChart() {
  const view = prepareCanvas($("chart")); if (!view || !state.chart?.bars?.length) return;
  const {ctx, width: w, height: h} = view, bars = state.chart.bars;
  const end = Math.max(1, bars.length - state.offset), begin = Math.max(0, end - state.viewCount), visible = bars.slice(begin, end);
  const left = 12, right = w - 69, top = 25, priceBottom = h * .59, volumeTop = h * .65, volumeBottom = h * .80, ratioTop = h * .86, bottom = h - 25;
  const lo = Math.min(...visible.map(x => x.low)), hi = Math.max(...visible.map(x => x.high));
  const pad = Math.max((hi - lo) * .12, hi * .002); const min = lo - pad, max = hi + pad;
  const step = (right - left) / visible.length, x = i => left + (i + .5) * step, y = price => priceBottom - (price - min) / (max - min) * (priceBottom - top);
  ctx.font = '10px "Segoe UI","Microsoft YaHei",sans-serif'; ctx.textAlign = "left";
  for (let i = 0; i <= 4; i++) { const line = top + (priceBottom - top) * i / 4; ctx.strokeStyle = "#edf1f6"; ctx.beginPath(); ctx.moveTo(left, line); ctx.lineTo(right, line); ctx.stroke(); ctx.fillStyle = "#94a1b2"; ctx.fillText(number(max - (max - min) * i / 4), right + 10, line + 3); }
  if ($("zones").checked) {
    const structure = state.chart.analysis?.structure;
    for (const [kind, color] of [["support", "32,156,131"], ["resistance", "224,91,102"]]) {
      const zone = structure?.[kind]; if (!zone) continue;
      ctx.save(); ctx.beginPath(); ctx.rect(left, top, right - left, priceBottom - top); ctx.clip();
      ctx.fillStyle = `rgba(${color},0.07)`; ctx.fillRect(left, y(zone.high), right - left, y(zone.low) - y(zone.high));
      ctx.setLineDash([4, 4]); ctx.strokeStyle = `rgba(${color},0.45)`; ctx.beginPath(); ctx.moveTo(left, y(zone.center)); ctx.lineTo(right, y(zone.center)); ctx.stroke();
      ctx.fillStyle = `rgba(${color},0.8)`; ctx.fillText(`${kind === "support" ? "当前支撑" : "当前阻力"} ${number(zone.center)}`, left + 6, y(zone.center) - 5); ctx.restore();
    }
  }
  const maxVolume = Math.max(...visible.map(x => x.volume), 1), bodyWidth = Math.max(1, Math.min(step * .65, 12));
  visible.forEach((bar, i) => {
    const color = bar.close >= bar.open ? "#df6270" : "#299f8a"; ctx.strokeStyle = color; ctx.fillStyle = color;
    ctx.beginPath(); ctx.moveTo(x(i), y(bar.high)); ctx.lineTo(x(i), y(bar.low)); ctx.stroke();
    ctx.fillRect(x(i) - bodyWidth / 2, Math.min(y(bar.open), y(bar.close)), bodyWidth, Math.max(1, Math.abs(y(bar.open) - y(bar.close))));
    const volumeHeight = bar.volume / maxVolume * (volumeBottom - volumeTop); ctx.globalAlpha = .65;
    ctx.fillRect(x(i) - bodyWidth / 2, volumeBottom - volumeHeight, bodyWidth, volumeHeight); ctx.globalAlpha = 1;
  });
  ctx.fillStyle = "#7c8da4"; ctx.fillText("成交量 · 手", left + 2, volumeTop - 7); ctx.fillText("相对量", left + 2, ratioTop - 6);
  const indicatorMap = new Map((state.chart.indicators || []).map(row => [row.date, row]));
  const ratios = visible.map(bar => indicatorMap.get(bar.date)?.relative_volume), maximumRatio = Math.max(3, ...ratios.filter(value => Number.isFinite(value)));
  const ry = value => bottom - value / maximumRatio * (bottom - ratioTop), threshold = state.defaults?.parameters.high_volume_ratio;
  if (threshold != null) { ctx.setLineDash([4, 4]); ctx.strokeStyle = "#c3cfe1"; ctx.beginPath(); ctx.moveTo(left, ry(threshold)); ctx.lineTo(right, ry(threshold)); ctx.stroke(); ctx.setLineDash([]); ctx.fillStyle = "#97a6b8"; ctx.fillText(`${threshold}×`, right + 10, ry(threshold) + 3); }
  ctx.strokeStyle = "#5f83c6"; ctx.lineWidth = 1.5; ctx.beginPath(); let connected = false;
  ratios.forEach((value, i) => { if (value == null || !Number.isFinite(value)) { connected = false; return; } if (connected) ctx.lineTo(x(i), ry(value)); else ctx.moveTo(x(i), ry(value)); connected = true; }); ctx.stroke(); ctx.lineWidth = 1;
  ctx.fillStyle = "#9aa7b8"; for (let i = 0; i < visible.length; i += Math.max(1, Math.floor(visible.length / 5))) ctx.fillText(visible[i].date.slice(5), x(i) - 13, h - 6);
  if ($("markers").checked) {
    const map = new Map(visible.map((bar, i) => [bar.date, i]));
    for (const event of state.chart.analysis?.events || []) {
      if (event.direction === "neutral") continue;
      const markerDay = event.confirmed_on || event.observed_on, i = map.get(markerDay); if (i == null) continue;
      const bullish = event.direction === "bullish", markerY = bullish ? y(visible[i].low) + 10 : y(visible[i].high) - 10;
      ctx.strokeStyle = bullish ? "#df6270" : "#299f8a"; ctx.fillStyle = ctx.strokeStyle; ctx.beginPath();
      ctx.moveTo(x(i), markerY + (bullish ? -4 : 4)); ctx.lineTo(x(i) - 3, markerY + (bullish ? 3 : -3)); ctx.lineTo(x(i) + 3, markerY + (bullish ? 3 : -3)); ctx.closePath();
      if (event.confirmed_on && event.status === "confirmed") ctx.fill(); else ctx.stroke();
    }
  }
  if (state.hover != null) {
    const i = Math.max(0, Math.min(visible.length - 1, Math.floor((state.hover.x - left) / step))), bar = visible[i];
    ctx.setLineDash([3, 3]); ctx.strokeStyle = "#b5c3d6"; ctx.beginPath(); ctx.moveTo(x(i), top); ctx.lineTo(x(i), bottom); ctx.stroke(); ctx.setLineDash([]);
    $("chartTooltip").hidden = false; $("chartTooltip").style.left = `${Math.min(w - 200, x(i) + 14)}px`; $("chartTooltip").style.top = "28px";
    $("chartTooltip").textContent = `${bar.date}\n开 ${number(bar.open)}   收 ${number(bar.close)}\n高 ${number(bar.high)}   低 ${number(bar.low)}\n成交量 ${number(bar.volume, 0)} 手\n相对量 ${number(ratios[i])}×`;
  } else $("chartTooltip").hidden = true;
}

$("chartWrap").addEventListener("wheel", event => { if (!state.chart) return; event.preventDefault(); state.viewCount = Math.max(20, Math.min(500, Math.round(state.viewCount * (event.deltaY > 0 ? 1.15 : .87)))); drawChart(); }, {passive: false});
$("chartWrap").addEventListener("pointerdown", event => { state.drag = {x: event.clientX, offset: state.offset}; $("chartWrap").setPointerCapture(event.pointerId); });
$("chartWrap").addEventListener("pointermove", event => { const rect = $("chartWrap").getBoundingClientRect(); state.hover = {x: event.clientX - rect.left}; if (state.drag && state.chart) state.offset = Math.max(0, Math.min(state.chart.bars.length - 1, state.drag.offset + Math.round((event.clientX - state.drag.x) / rect.width * state.viewCount))); drawChart(); });
$("chartWrap").addEventListener("pointerup", () => { state.drag = null; });
$("chartWrap").addEventListener("pointerleave", () => { state.hover = null; if (!state.drag) drawChart(); });
$("resetZoom").onclick = () => { state.viewCount = 90; state.offset = 0; drawChart(); };
$("zones").onchange = drawChart; $("markers").onchange = drawChart;
new ResizeObserver(() => { drawChart(); drawEquity(); }).observe(document.querySelector("main"));

async function moveCursor(index) {
  if (!state.dates.length) return; const minimum = Number($("cursor").min);
  state.cursor = Math.max(minimum, Math.min(state.dates.length - 1, index)); $("cursor").value = String(state.cursor);
  await load(false, state.dates[state.cursor]);
}
$("cursor").onchange = () => { state.playing = false; $("play").textContent = "▶ 播放"; moveCursor(Number($("cursor").value)); };
$("previous").onclick = () => moveCursor(state.cursor - 1); $("next").onclick = () => moveCursor(state.cursor + 1);
$("latest").onclick = () => { state.playing = false; $("play").textContent = "▶ 播放"; moveCursor(state.dates.length - 1); };
$("play").onclick = async () => {
  state.playing = !state.playing; $("play").textContent = state.playing ? "Ⅱ 暂停" : "▶ 播放";
  if (state.playing && state.cursor >= state.dates.length - 1) await moveCursor(Number($("cursor").min));
  while (state.playing && state.cursor < state.dates.length - 1) { await moveCursor(state.cursor + 1); await new Promise(resolve => setTimeout(resolve, 500)); }
  state.playing = false; $("play").textContent = "▶ 播放";
};
$("load").onclick = () => load(true);
let searchTimer;
$("security").addEventListener("input", () => { clearTimeout(searchTimer); searchTimer = setTimeout(async () => { try { const data = await api(`securities?q=${encodeURIComponent($("security").value)}&limit=20`); $("securities").replaceChildren(); for (const stock of data.items || []) { const option = document.createElement("option"); option.value = stock.security_id || `${stock.market}:${stock.code}`; option.label = stock.name || ""; $("securities").append(option); } } catch (error) { notice(error.message, "error"); } }, 300); });
$("tradeStart").onchange = () => load(false, state.chart?.bars?.at(-1)?.date || null);

async function submit(kind) {
  if (!state.chart || state.chart.security_id !== $("security").value.trim()) {
    notice("请先加载所选证券的真实行情。", "error"); return;
  }
  const payload = {...baseRequest(), kind, request_id: crypto.randomUUID()};
  if (kind === "analyze" && state.chart?.bars?.length) payload.cursor_date = state.chart.bars.at(-1).date;
  if (kind === "backtest") Object.assign(payload, {trade_start: $("tradeStart").value, initial_cash: $("cash").value,
    maximum_position_fraction: String(Number($("position").value) / 100), maximum_holding_sessions: Number($("holding").value),
    costs: {commission_rate: $("commission").value, minimum_commission: $("minimumCommission").value,
      transfer_rate: $("transfer").value, sell_stamp_rate: $("stamp").value, slippage_bps: $("slippage").value}});
  try {
    if (kind === "backtest") { state.curve = []; drawEquity(); $("equityEmpty").hidden = false; $("backtestErrors").hidden = true; for (const id of ["totalReturn", "drawdown", "closedTrades", "fees"]) $(id).textContent = "-"; $("trades").replaceChildren(emptyRow("等待本次回测结果", 7)); }
    const task = await api("runs", payload); state.run = task.run_id; state.runSecurity = payload.security_id; $("jobPanel").hidden = false; $("runId").textContent = task.run_id;
    $("export").disabled = true; poll(task.run_id, kind);
  } catch (error) { notice(error.message, "error"); }
}
async function poll(runId, kind) {
  try {
    const task = await api(`runs/${runId}`); if (state.run !== runId) return;
    $("jobLabel").textContent = `${name(task.status)} · ${task.processed ?? 0} / ${task.total ?? "-"}`;
    $("progress").value = task.progress || 0; $("cancel").disabled = !["queued", "running", "saving"].includes(task.status);
    if (["queued", "running", "saving"].includes(task.status)) { setTimeout(() => poll(runId, kind), 800); return; }
    $("export").disabled = false;
    const result = task.result || {}, errors = [...(task.errors || []), ...(result.errors || [])];
    if (state.runSecurity !== $("security").value.trim()) {
      notice(`${state.runSecurity} 的研究任务${name(task.status)}，记录已保留。当前证券界面不显示该任务的收益。`, "warning");
      return;
    }
    if (kind === "backtest") {
      badge("backtestStatus", name(task.status), ["completed", "partial"].includes(task.status) ? "good" : "bad");
      const metrics = result.metrics || {}; $("totalReturn").textContent = percent(metrics.total_return); $("drawdown").textContent = percent(metrics.maximum_drawdown);
      $("closedTrades").textContent = metrics.closed_trades ?? "-"; $("fees").textContent = number(metrics.fees_paid);
      state.curve = result.equity_curve || []; $("equityEmpty").hidden = state.curve.length > 0; drawEquity();
      $("backtestErrors").hidden = !errors.length; $("backtestErrors").textContent = errors.join("；"); $("backtestErrors").className = "notice error";
      const trades = await api(`runs/${runId}/trades?limit=500`); $("trades").replaceChildren();
      for (const trade of trades.items || []) { const tr = document.createElement("tr"); for (const value of [trade.date, trade.signal_date, trade.side === "buy" ? "买入" : "卖出", trade.quantity, number(trade.price), number(trade.fee), `${name(trade.status)} · ${name(trade.reason)}`]) textCell(tr, value); $("trades").append(tr); }
      if (!trades.items?.length) $("trades").append(emptyRow(errors.length ? "输入或执行证据不足，未生成交易" : "本次没有符合规则的成交", 7));
    }
    notice(errors.length ? `${name(task.status)}：${errors.join("；")}` : `研究任务 ${name(task.status)}，保存读回${task.readback_verified ? "已核验" : "未核验"}。运行 ID：${runId}`, errors.length ? "error" : "");
  } catch (error) { notice(`任务查询失败：${error.message}。运行 ID：${runId}`, "error"); }
}
$("saveAnalysis").onclick = () => submit("analyze"); $("backtest").onclick = () => submit("backtest");
$("cancel").onclick = async () => { if (state.run) { try { await api(`runs/${state.run}/cancel`, {}); notice("取消请求已记录，等待任务回执。"); } catch (error) { notice(error.message, "error"); } } };
$("export").onclick = () => { if (state.run) window.location.assign(`/vpa/api/runs/${state.run}/export`); };
$("referenceFile").onchange = async event => { const file = event.target.files?.[0]; if (!file) return; try { if (file.size > 2 * 1024 * 1024) throw new Error("证据文件不能超过 2 MB"); const receipt = await api("references", JSON.parse(await file.text())); notice(`执行证据保存${receipt.readback_verified ? "读回核验通过" : "待核验"}；来源真实性仍须由证据提供方负责。`); await load(false, state.chart?.bars?.at(-1)?.date || null); } catch (error) { notice(error.message, "error"); } finally { event.target.value = ""; } };

function drawEquity() {
  const view = prepareCanvas($("equity")); if (!view || !state.curve.length) return;
  const {ctx, width: w, height: h} = view, values = state.curve.map(row => Number(row.equity));
  const lo = Math.min(...values), hi = Math.max(...values), pad = Math.max((hi - lo) * .2, hi * .001), left = 15, right = w - 65, top = 20, bottom = h - 30;
  const y = value => bottom - (value - lo + pad) / (hi - lo + 2 * pad) * (bottom - top), x = i => left + i / Math.max(1, values.length - 1) * (right - left);
  ctx.font = '10px "Segoe UI",sans-serif';
  for (let i = 0; i < 4; i++) { const py = top + i * (bottom - top) / 3; ctx.strokeStyle = "#edf1f6"; ctx.beginPath(); ctx.moveTo(left, py); ctx.lineTo(right, py); ctx.stroke(); ctx.fillStyle = "#94a1b2"; ctx.fillText(number(hi + pad - i * (hi - lo + 2 * pad) / 3, 0), right + 8, py + 3); }
  ctx.beginPath(); values.forEach((value, i) => i ? ctx.lineTo(x(i), y(value)) : ctx.moveTo(x(i), y(value))); ctx.strokeStyle = "#3979d7"; ctx.lineWidth = 2; ctx.stroke();
  ctx.lineTo(x(values.length - 1), bottom); ctx.lineTo(left, bottom); ctx.closePath(); const gradient = ctx.createLinearGradient(0, top, 0, bottom); gradient.addColorStop(0, "#3979d725"); gradient.addColorStop(1, "#3979d700"); ctx.fillStyle = gradient; ctx.fill();
  ctx.fillStyle = "#94a1b2"; ctx.fillText(state.curve[0].date, left, h - 7); ctx.fillText(state.curve.at(-1).date, Math.max(left, right - 60), h - 7);
}

(async () => {
  try {
    state.defaults = await api("defaults"); const defaults = state.defaults, policy = defaults.policy;
    $("security").value = defaults.security_id; $("start").value = defaults.start_date; $("end").value = defaults.end_date || "";
    $("versionLabel").textContent = `${defaults.parameters.version} · 日线研究`;
    $("cash").value = policy.default_initial_cash; $("position").value = String(Number(policy.default_maximum_position_fraction) * 100); $("holding").value = String(policy.maximum_holding_sessions);
    for (const [id, key] of [["commission", "commission_rate"], ["minimumCommission", "minimum_commission"], ["transfer", "transfer_rate"], ["stamp", "sell_stamp_rate"], ["slippage", "slippage_bps"]]) $(id).value = policy.costs[key];
    if (defaults.end_date) await load(true); else { badge("connectionBadge", "数据不可用", "warn"); notice("服务已连接，但未读取到默认证券行情。请选择库中已有证券。", "warning"); }
  } catch (error) { badge("connectionBadge", "服务不可用", "bad"); notice(error.message, "error"); }
})();
