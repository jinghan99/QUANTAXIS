# 缠论指标工具箱设计

| 项 | 值 |
|---|---|
| 状态 | 阶段 1 **已实现**（缠论页专用）；阶段 2（抽公共组件、迁移 K 线详情）待做 |
| 代码 | `components/strategies/chan/chanIndicatorCatalog.ts`、`ChanToolbox.vue` |
| 偏好存储 | `localStorage['qa.chan.indicators.v2']` |

## 1. 为什么分组

整改前页面把 10 个开关平铺一行（笔/线段/中枢/买卖点/分型/均线/MACD/成交量/周线中枢/月线中枢），
问题：不可分组、不可持久化、均线周期写死、数据不足也不提示。

分组依据是「作用位置」而不是「数据类型」：

| 分组 | 作用位置 | 项 |
|---|---|---|
| 主图叠加 MAIN | 画在 K 线上 | 均线预设（短线 5/10/20、中线 20/60、长线 60/120/250、全部）+ MA5/10/20/60/120/250 单周期 |
| 缠论结构 CHAN | 画在主图上的结构元素 | 笔、线段、中枢、买卖点、分型 |
| 高级别中枢 OVERLAY | 主图上的虚线框 | 周线中枢、月线中枢（仅列出当前级别可用的更高级别） |
| 副图 SUB | 主图下方的独立 pane | 成交量、MACD(12,26,9) |

## 2. 默认值（与整改前一致）

```ts
maPeriods: [20, 60]
bi: true, xd: false, zs: true, signals: true, fx: false
overlayW: true, overlayM: false
subs: ['VOL', 'MACD']
```

- 分型默认关：每根 K 线一个箭头，是最大的噪声源；
- 线段默认关：与笔重复度高；
- 周线中枢默认开：这是"一图多级别"的核心信息。

## 3. 状态与校验

```ts
interface ChanIndicatorPreferences {
  version: 2
  maPeriods: number[]      // ⊆ [5,10,20,60,120,250]，去重升序
  bi/xd/zs/signals/fx: boolean
  overlayW/overlayM: boolean
  subs: ('VOL'|'MACD')[]
}
```

校验规则（`parseChanPreferences`）：

| 输入 | 处理 |
|---|---|
| JSON 损坏 / 非对象 | 回退默认 |
| `version` 不匹配 | 回退默认（不猜测旧结构） |
| `maPeriods` 含非法值 | 丢弃非法项、去重、升序 |
| `subs` 含未知键 | 丢弃未知项 |
| 布尔字段非布尔 | 该字段回退默认 |

**不做**：静默补 0、把缺失指标当"关闭"、把错误偏好当空对象继续。

## 4. 与图表的分工

| 层 | 职责 |
|---|---|
| `ChanToolbox.vue` | 只编辑偏好，emit `update:modelValue`；负责分组 UI、角标、chips、恢复默认 |
| `ChanView.vue` | 持久化偏好；把偏好映射成图表 props；`overlayW/M` 变化时**触发对应的周/月数据请求**（失败时主图不受影响） |
| `ChanChart.vue` | 只负责画：`maPeriods`、`showBi/showXd/showZs/showSignals/showFx`、`showVol/showMacd`；副图数量决定总高（420 + 110×N），**主图高度不变** |

## 5. 副图与高度

```
主图 420px
+ 成交量 110px
+ MACD   110px
= 640px（默认）
```

- 关掉 MACD → 530px（实测）；
- `applyPaneRatios()` 用 `setStretchFactor` 保持比例，不改主图比例；
- 中枢叠加层的 canvas 依赖容器高度，`drawZones` 的签名里已包含宽高，高度变化会自动重绘。

## 6. 数据不足的处理

- 均线周期 > 当前 bar 数时按钮标灰（`missing`），并提示"当前 N 根，需 M 根"，**不绘制**；
- 高级别叠加请求失败：卡片外提示"周线中枢不可用：…"，主图正常；
- 工具箱里不显示"0 值指标"或伪造的均线起点。

## 7. 验证

| 层 | 用例 | 结果 |
|---|---|---|
| 纯函数 | 默认值、版本回退、损坏 JSON、非法周期/未知副图、序列化往返、预设匹配、数据不足、角标计数 | 12 条通过 |
| 组件 | 分组渲染、均线周期 emit、副图 emit、MA250 标灰 | 含在上条 |
| 浏览器 | 打开工具箱（角标 8）→ 关 MACD → 图高 640→530、pane 6→4、偏好写入 `qa.chan.indicators.v2` | 通过，console error 0 |

## 8. 阶段 2（未做）

抽 `shared/components/IndicatorToolbox.vue`，与 K 线详情页共用：

- 需要先把 KlineChart 内嵌的工具箱（`KlineChart.vue:702-760`）、`applyPaneRatios`、
  `indicatorKey` 偏好键抽成通用接口；
- 回归范围包括 K 线详情的 6 个指标 + 4 组均线预设；
- 收益：两页同一套交互，新增策略页可直接复用。

在此之前，缠论工具箱为**独立实现**，与 K 线详情保持相同的视觉与交互约定。
