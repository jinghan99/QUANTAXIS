/** Shared chart contracts (kept outside SFCs so views can import the types). */
export interface ChartMarker {
  time: string
  tone: 'up' | 'down' | 'flat'
  text?: string
}

/**
 * 缠论结构图层（共享契约）。
 *
 * 结构由后端 `/chan/chart` 计算，前端只负责绘制；`shared/` 不依赖策略 API，
 * 页面把响应映射成这些字段后传给 `KlineChart`。
 */
export interface ChanLayerFx {
  dt: string
  mark: 'G' | 'D'
  grade?: string
}

export interface ChanLayerSegment {
  sdt: string
  edt: string
  start: number
  end: number
  direction?: number
}

export interface ChanLayerZone {
  sdt: string
  edt: string
  zg: number
  zd: number
  zz?: number
  level?: number
}

export interface ChanLayerSignal {
  dt: string
  direction: number
  text: string
}

export interface ChanLayers {
  fx?: ChanLayerFx[]
  bi?: ChanLayerSegment[]
  xd?: ChanLayerSegment[]
  zs?: ChanLayerZone[]
  signals?: ChanLayerSignal[]
  /** 结构计算口径：`raw` / `qfq`；与主图口径不一致时不得叠加。 */
  adjustment?: string
  /** 工具箱/卡片展示的口径说明。 */
  note?: string
}
