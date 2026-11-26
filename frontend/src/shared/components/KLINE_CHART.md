# K 线组件设计与 TradingView 对齐说明

## 结论

`frontend/` 已经使用 TradingView 官方开源库 **Lightweight Charts™**（`lightweight-charts@5.2.1`，Apache-2.0），不是 TradingView 商业版 Charting Library，也不是旧社区的前端框架。本批不更换技术栈，而是在现有 `KlineChart.vue` 上修正视口、缩放、价格比例和更新方式。

- 官方文档：<https://tradingview.github.io/lightweight-charts/>
- 时间轴与逻辑区间：<https://tradingview.github.io/lightweight-charts/docs/time-scale>
- 多窗格：<https://tradingview.github.io/lightweight-charts/docs/panes>
- 实时更新建议：<https://tradingview.github.io/lightweight-charts/examples/data/realtime-updates>

Lightweight Charts 提供 K 线、坐标轴、十字光标、多 pane、滚轮/双指连续缩放和拖拽平移；它不提供 TradingView 商业版的完整工具栏和指标库，指标仍由本组件计算。库的许可证要求署名 TradingView，因此图表保留 `attributionLogo`。

## 原实现的问题

1. `watch(bars)` 直接 `rebuild()`：每次数据变化都销毁并重建图表，缩放、平移、窗格高度全部丢失；VPA 逐根回放每 400ms 触发一次。
2. 初始视口固定 `bars.length - 120`，与容器宽度无关：窄屏过密、宽屏过疏，无法做到“最佳比例”。
3. 同时开启 `fixLeftEdge` 与 `fixRightEdge`：库会把最小 bar spacing 限制为 `width / barCount`，无法继续缩小/缩放查看更大范围；`rightOffset` 也被右边缘固定抵消。
4. 没有显式缩放控件或重置入口；`compact` 模式又完全关闭交互。
5. 时间轴固定输出 `YYYY-MM-DD`，密集显示时标签拥挤；TradingView 风格通常使用 `MM-DD`（跨年时 `YYYY-MM`）。
6. 指标重绘时每根 MACD 柱都调用 `getComputedStyle`，回放时产生大量重复样式读取。

## 新设计

### 1. 纯函数视口算法

新增 `klineViewport.ts`，与 Vue/图表实例解耦，便于单元测试：

- `normalizeBars`: 按日期升序、去重（后出现覆盖前者）、过滤非法 OHLC；满足 Lightweight Charts 对严格升序且唯一时间的要求。被忽略的数量会以“已忽略 N 根无效/重复 K 线”显示，不静默掩盖。
- `computeAutoViewport`: 根据 `barCount`、时间轴实际宽度、`compact` 计算初始逻辑区间。
  - 可读区间：桌面 `3.5px/根` 到 `32px/根`，紧凑图 `3px` 到 `14px`。
  - 数据量适中：全部显示，并加右侧 3 根（紧凑 1 根）和左侧约 36px 的标签留白。
  - 数据量过大：只显示最新可读的一段，其余通过缩放/平移查看。
  - 数据量很少：按最大可读间距居中，避免把一根 K 线拉满全屏。
- `zoomRange`: 以当前视口中心按倍率连续缩放，供工具栏按钮使用。
- `tickLabel`: 一年内 `MM-DD`，更长区间 `YYYY-MM`；十字光标仍显示完整日期。

### 2. 图表实例只创建一次

`KlineChart.vue` 在 `onMounted` 创建图表，后续：

- 数据变化只更新 series 数据，不销毁图表。
- 指标开关只增删指标 series，保留当前逻辑区间。
- `viewport-key` 变化（证券/周期/复权/查询窗口）才重新自动适配。
- 追加/回放新 K 线时，如果用户仍在右边缘，视口跟随 1 根；否则保持用户当前缩放位置。
- 用户滚轮、拖拽或点缩放按钮后进入手动视图；窗口 resize 保留时间区间。点“重置”恢复自动适配。

### 3. 无级缩放

- 保留 Lightweight Charts 原生滚轮、双指、坐标轴拖拽缩放：`handleScale.mouseWheel/pinch`。
- `minBarSpacing: 0.5`、`maxBarSpacing: 80`，缩放连续、无固定档位。
- 关闭左右边缘固定，允许缩放到数据之外并保留右侧空间。
- 工具栏新增 `－ / ＋ / 重置`，按钮缩放围绕视口中心；`重置`按容器宽度重新计算最佳比例。

### 4. 价格与窗格比例

- 主图 `autoScale: true`，上下各留 10% 价格边距，保留当前价虚线和右侧价格标签。
- **主图定高、副图向下追加**：`height` 表示主图高度；每开一个副图，容器总高增加固定
  `110px`（与缠论图 `SUB_HEIGHT` 一致），主图不会被压缩。例如主图 480 + VOL = 总高
  590；再加 MACD = 700。窗格 `setStretchFactor` 也按 `height / 110` 像素分配，不再用
  90/16/12/10/10 的相对权重切同一块高度。图表保持 `autoSize: true`，由容器 inline
  高度驱动，不再额外传 `height`，避免与库的尺寸告警冲突。
- 窗格分隔条可拖拽（非 compact），拖拽只影响当次会话，不写偏好。
- 时间轴标签改为 `MM-DD` / `YYYY-MM`，避免密集中文日期标签重叠。

### 5. 指标工具箱

原工具栏是一排扁平按钮（`MA/BOLL/VOL/MACD/RSI/KDJ`），主图与副图指标混在一起；
均线固定 `5/10/20`，没有周期选择、数值图例和记忆。现改为分组弹出面板：

- **入口**：工具栏左侧「指标工具箱」按钮，徽标显示已启用指标组数量。
- **主图叠加**：均线组预设（短线 `5/10/20`、中线 `20/60`、长线 `60/120/250`、
  全部 `5/10/20/60/120/250`）与固定周期勾选（5/10/20/60/120/250）；BOLL(20,2)。
  主图均线与 BOLL 二选一，面板内有明确说明。
- **副图**：成交量（VOL + VMA5/10）、MACD(12,26,9)、RSI(14)、KDJ(9,3,3)、
  ATR(14)（Wilder 平滑，价格单位；不足 15 根不绘制）。
- **缠论结构**（只有调用方传入 `chan`/`chan-available` 时显示）：分型、笔、线段、
  中枢、买卖点；默认全关，可由调用方用 `default-chan` 指定首次默认值（例如 ChanVPA
  页面默认开启笔/中枢/买卖点）；用户手动切换后以本地偏好为准。结构来自后端
  `/chan/chart` 或策略接口，`KlineChart` 只负责绘制，
  不请求数据。中枢画在独立 canvas 叠加层，日期按主图 bar 吸附；笔/线段/标记会裁剪到
  当前 K 线窗口，避免改变时间轴。结构复权口径与主图不一致时页面必须不传 `chan`
  （或显示明确原因），不能把不复权结构贴到前复权 K 线上。
- **默认值**：`MA5/10/20/60 + 成交量`，与缠论图的均线周期一致；缠论结构默认关闭。
- **已启用标签**：每个指标组显示为可移除标签（`×`），切换指标保持当前缩放/平移。
- **均线数值**：工具栏下方单独一行显示 `MA5 10.06 MA10 10.03 …`；数据不足时显示
  `MA250 数据不足（需 250 根）`，不绘制半截线，也不静默隐藏。
- **记忆**：按页面 `indicator-key`（`market` / `vpa` / `funnel-stock`）写入
  `localStorage` 的 `qa.kline.indicators.v1:<key>`（key 名保留兼容）；内部版本为 2，
  解析时兼容 v1 并补 `chan` 默认值，损坏或未知版本才回退默认值。
- **范围限制**：周期为固定预设，不开放任意参数输入；`compact` 驾驶舱图不显示工具栏，
  保持原有轻量行为。

实现拆分为 `indicatorCatalog.ts`（纯函数：预设、颜色、校验、序列化）与
`KlineChart.vue`（面板交互与 series 渲染），便于单测与复用。

缠论图层复用方式（`shared/` 不请求业务数据）：

```vue
<KlineChart
  :bars="bars"
  :chan="chanLayers"        <!-- ChanLayers：bi/xd/zs/signals/fx + adjustment -->
  :chan-available="true"
  :default-chan="{ bi: true, zs: true, signals: true }"  <!-- 仅首次/无本地偏好时生效 -->
  :chan-note="'结构按前复权日线计算（窗口 …）；只显示当前 K 线窗口内的结构。'"
/>
```

`chan` 为 `null` 时分组仍显示但开关禁用（加载中/不可用）；`chan-available=false`
或未传该 prop 时整个分组不出现，适合尚未接入结构的页面。

## 文件与验证

| 文件 | 作用 |
| --- | --- |
| `src/shared/components/KlineChart.vue` | 图表生命周期、series、缩放、窗格、十字光标、指标工具箱、缠论图层 |
| `src/shared/components/indicatorCatalog.ts` | 指标分组、均线预设/颜色、本地偏好校验与序列化 |
| `src/shared/components/chanOverlay.ts` | 缠论日期吸附、中枢框绘制（与 `ChanChart` 共用） |
| `src/shared/components/klineViewport.ts` | 视口/缩放/标签/数据规范化纯函数 |
| `tests/frontend/indicator-catalog.test.ts` | 预设、周期校验、数据不足、偏好解析/序列化 |
| `tests/frontend/kline-viewport.test.ts` | 算法边界、居中、长历史、标签、数据清洗 |
| `tests/frontend/kline-chart.test.ts` | 单实例、自动适配、连续缩放、追加跟随、工具箱与持久化 |

验证命令：

```bash
npm --prefix frontend test
npm --prefix frontend run build
```

浏览器验收（2026-11-05，Vite 19091 + 后端 18089）：`#/market?security=SZ:300390` 切换“1 年”后，239 根 K 线按 1280px 容器自动铺满；`－/＋` 与滚轮连续缩放，`重置`恢复全量；同时打开 BOLL/VOL/MACD/RSI/KDJ 无控制台错误。紧凑驾驶舱单根 K 线按最大可读间距居中。

2026-11-11 指标工具箱复验：`#/market/kline`（浦发银行）与 `#/strategies/vpa`（贵州茅台）打开工具箱，长线 `60/120/250` 预设、MA250 数据不足提示、MACD 副图、BOLL 与均线互斥、刷新后按 `market`/`vpa` 分别保留偏好均正常；console 0 error。截图见 `samples/indicator-toolbox/`。

2026-11-14 主图定高复验：`#/market/kline?security=SH:600000` 默认 590px（480 主图 + 110 VOL），开 MACD 后 700px，主图仍 480；`#/strategies/vpa` 为 530px（420 主图 + 110 VOL）；`#/strategies/chan` 保持 640px（420 + 2×110）。缠论分组开笔/中枢后 canvas 与图表同高，qfq/raw 两种口径均能叠加；console 0 error / 0 warning。截图见 `samples/chan-kline/`。

2026-11-23 ATR(14) 复验：`#/market/kline?security=SH:600000` 开启 ATR 后总高 590 → 700px，chip 出现「ATR ×」，刷新后保持；`#/strategies/vpa` 530 → 640px；`#/strategies/chan?security=SH:600000` 640 → 750px、角标 8 → 9，刷新后仍开启；三页 console 0 error。截图见 `samples/indicator-toolbox/atr-*.png`。

## 边界

- 后端 `/desk/kline` 单次最多 2000 根；本批不改变数据接口，也不做历史增量加载。需要更长历史时应另批设计分页加载与缓存。
- 指标仍在前端按已加载数据计算；副图数值精度和窗口高度受组件高度限制。
- compact 图不做交互，避免首页滚轮被图表劫持；它仍使用同一自动适配算法。
