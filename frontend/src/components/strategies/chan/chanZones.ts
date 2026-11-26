/** 中枢叠加层的跨级别日期对齐（纯函数，便于单测）。 */
import type { ChanFreq } from '../../../api/strategies/chan'

// 共享实现放在 `shared/components/chanOverlay.ts`，这里保留导出以兼容既有引用。
export { snapToBar } from '../../../shared/components/chanOverlay'

/** 叠加层配色：与主图中枢（紫色）区分开，避免同为紫导致混淆。 */
export const ZONE_OVERLAY_COLORS: Record<string, string> = {
  W: '#f0b429',
  M: '#13c2c2',
}

/** 主图级别 → 可叠加的更高一级（60m → 日 → 周 → 月）。 */
export const HIGHER_LEVEL: Record<ChanFreq, ChanFreq[]> = {
  '60m': ['D', 'W', 'M'],
  D: ['W', 'M'],
  W: ['M'],
  M: [],
}
