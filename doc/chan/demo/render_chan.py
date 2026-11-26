"""生成缠论图表演示页（自包含 HTML，无外部依赖）。

用法::

    /home/jinghan/.venvs/quantaxis/bin/python doc/chan/demo/render_chan.py

输出 ``doc/chan/demo/chan_demo.html``，包含：

- K 线（原始）
- 分型（顶/底三角 + 强弱着色）
- 笔（折线）
- 线段（粗折线）
- 中枢（矩形 + 中轴）
- 走势类型标签
- 三类买卖点标记
- 成交量与 MACD 副图
- 指标数据表格（每根 K 线一行）

数据为确定性合成行情，仅用于验证渲染与结构计算，不代表实盘。
"""
from __future__ import annotations

import json
import pathlib
import sys
from datetime import datetime, timedelta

ROOT = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "QUANTAXIS" / "QAIndicator"))

from chan.chart import to_table_rows  # noqa: E402
from chan.engine import analyze  # noqa: E402

__all__ = ["build_demo", "render"]


def build_demo():
    """构造一段有中枢、有线段、有三买/三卖的合成行情。"""
    # 折线点：上涨 -> 盘整（3 段重叠）-> 突破 -> 回抽 -> 上涨
    # 形态：震荡（形成中枢）-> 突破 -> 回抽不破中枢上沿（三买）-> 加速
    points = [
        10.0, 9.26, 10.46, 9.83, 9.56, 10.67, 9.92, 10.67,
        10.29, 10.9, 9.95, 9.85, 10.74, 10.48, 9.75, 11.03,
        10.93, 11.88, 12.53, 13.62, 13.11, 14.31, 13.8, 15.12,
        16.13, 16.7, 15.62, 15.82, 14.82, 15.55,
    ]
    bars = []
    dt = datetime(2024, 1, 2, 9, 30)
    idx = 0
    prev = points[0]
    for target in points[1:]:
        for k in range(1, 7):
            price = prev + (target - prev) * k / 6
            open_ = prev + (target - prev) * (k - 0.5) / 6
            bars.append(
                type(
                    "B",
                    (),
                    {
                        "symbol": "DEMO",
                        "dt": dt,
                        "open": open_,
                        "high": max(open_, price) + 0.12,
                        "low": min(open_, price) - 0.12,
                        "close": price,
                        "vol": 1000 + (idx % 7) * 37,
                        "amount": (1000 + (idx % 7) * 37) * price,
                        "freq": "D",
                        "idx": idx,
                    },
                )()
            )
            dt += timedelta(days=1)
            idx += 1
        prev = target

    from chan.bars import RawBar

    raw = [
        RawBar(
            symbol=b.symbol,
            dt=b.dt,
            open=b.open,
            high=b.high,
            low=b.low,
            close=b.close,
            vol=b.vol,
            amount=b.amount,
            freq=b.freq,
            idx=b.idx,
        )
        for b in bars
    ]
    result = analyze(raw)
    return result


def render(result, out_path: pathlib.Path) -> pathlib.Path:
    from chan.chart import to_chart_payload

    payload = to_chart_payload(result)
    table = to_table_rows(result)[:30]
    html = _TEMPLATE.replace("__PAYLOAD__", json.dumps(payload, ensure_ascii=False))
    html = html.replace("__TABLE__", json.dumps(table, ensure_ascii=False))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html, encoding="utf-8")
    return out_path


_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<link rel="icon" href="data:,">
<title>缠论结构演示</title>
<style>
  :root { --bg:#0f1419; --fg:#d7dde5; --grid:#1f2933; --up:#e05252; --down:#3aa76d; }
  body { margin:0; background:var(--bg); color:var(--fg); font:13px/1.6 -apple-system, "Segoe UI", "Microsoft YaHei", sans-serif; }
  header { padding:12px 16px; border-bottom:1px solid var(--grid); }
  h1 { margin:0; font-size:15px; font-weight:600; }
  .meta { color:#8b98a5; font-size:12px; margin-top:4px; }
  .controls { padding:8px 16px; display:flex; gap:14px; align-items:center; flex-wrap:wrap; color:#c9d4e0; font-size:12px; }
  .controls label { cursor:pointer; user-select:none; }
  .controls button { background:#1f2933; color:#d7dde5; border:1px solid #33414f; border-radius:4px; padding:4px 10px; cursor:pointer; }
  .controls button:hover { background:#2b3947; }
  .legend { padding:8px 16px; display:flex; gap:16px; flex-wrap:wrap; color:#8b98a5; font-size:12px; }
  .dot { display:inline-block; width:9px; height:9px; border-radius:2px; margin-right:5px; }
  #wrap { padding:0 8px 24px; }
  canvas { width:100%; height:auto; display:block; }
  table { border-collapse:collapse; width:100%; font-size:12px; margin-top:12px; }
  th,td { border-bottom:1px solid var(--grid); padding:4px 6px; text-align:right; }
  th:first-child, td:first-child { text-align:left; }
  th { color:#8b98a5; font-weight:500; position:sticky; top:0; background:var(--bg); }
  .empty { color:#8b98a5; padding:16px; }
</style>
</head>
<body>
<header>
  <h1>缠论结构演示 · <span id="sym"></span></h1>
  <div class="meta" id="meta"></div>
</header>
<div class="controls">
  <label><input type="checkbox" id="cb_fx" checked> 分型</label>
  <label><input type="checkbox" id="cb_bi" checked> 笔</label>
  <label><input type="checkbox" id="cb_xd" checked> 线段</label>
  <label><input type="checkbox" id="cb_zs" checked> 中枢</label>
  <label><input type="checkbox" id="cb_sig" checked> 买卖点</label>
  <label><input type="checkbox" id="cb_trend" checked> 走势标签</label>
  <button id="btn_csv">导出表格 CSV</button>
</div>
<div class="legend">
  <span><i class="dot" style="background:#e05252"></i>阳线</span>
  <span><i class="dot" style="background:#3aa76d"></i>阴线</span>
  <span><i class="dot" style="background:#f0b429"></i>笔</span>
  <span><i class="dot" style="background:#5aa9e6"></i>线段</span>
  <span><i class="dot" style="background:#7b61ff"></i>中枢</span>
  <span><i class="dot" style="background:#ff7a45"></i>买点</span>
  <span><i class="dot" style="background:#13c2c2"></i>卖点</span>
</div>
<div id="wrap">
  <canvas id="chart" width="1600" height="720"></canvas>
  <div id="tbl"></div>
</div>
<script>
const P = __PAYLOAD__;
const T = __TABLE__;

const cv = document.getElementById('chart');
const ctx = cv.getContext('2d');
const W = cv.width, H = cv.height;
const PAD = {l:56, r:16, t:16, b:20};
const PRICE_H = 470, VOL_H = 90, MACD_H = 120;
const GAP = 10;

document.getElementById('sym').textContent = P.meta.symbol + ' / ' + P.meta.freq;
document.getElementById('meta').textContent =
  'bars=' + P.meta.bars + ' · 分型=' + P.fx.length + ' · 笔=' + P.bi.length +
  ' · 线段=' + P.xd.length + ' · 中枢=' + P.zs.length + ' · 信号=' + P.signals.length +
  ' · 状态=' + P.meta.state + ' · params=' + P.meta.params_hash;

const bars = P.bars;
const n = bars.length;
const xw = (W - PAD.l - PAD.r) / Math.max(n, 1);
const idxByDt = new Map(bars.map((b, i) => [b.dt, i]));

let lo = Math.min(...bars.map(b => b.low));
let hi = Math.max(...bars.map(b => b.high));
const pad = (hi - lo) * 0.08;
lo -= pad; hi += pad;

const priceTop = PAD.t;
const priceBot = priceTop + PRICE_H;
const volTop = priceBot + GAP;
const volBot = volTop + VOL_H;
const macdTop = volBot + GAP;
const macdBot = macdTop + MACD_H;

const y = v => priceBot - (v - lo) / (hi - lo) * PRICE_H;
const x = i => PAD.l + (i + 0.5) * xw;

function line(x1, y1, x2, y2, color, width) {
  ctx.beginPath(); ctx.strokeStyle = color; ctx.lineWidth = width || 1;
  ctx.moveTo(x1, y1); ctx.lineTo(x2, y2); ctx.stroke();
}

function drawGrid() {
  ctx.strokeStyle = '#1f2933'; ctx.lineWidth = 1;
  for (let k = 0; k <= 5; k++) {
    const v = lo + (hi - lo) * k / 5;
    const yy = y(v);
    line(PAD.l, yy, W - PAD.r, yy, '#1f2933', 1);
    ctx.fillStyle = '#5b6b7a'; ctx.font = '11px sans-serif'; ctx.textAlign = 'right';
    ctx.fillText(v.toFixed(2), PAD.l - 6, yy + 4);
  }
}

function drawBars() {
  bars.forEach((b, i) => {
    const up = b.close >= b.open;
    ctx.strokeStyle = up ? '#e05252' : '#3aa76d';
    ctx.fillStyle = up ? '#e05252' : '#3aa76d';
    const cx = x(i);
    line(cx, y(b.high), cx, y(b.low), ctx.strokeStyle, 1);
    const oy = y(b.open), cy = y(b.close);
    const top = Math.min(oy, cy), h = Math.max(Math.abs(cy - oy), 1);
    ctx.fillRect(cx - xw * 0.3, top, xw * 0.6, h);
  });
}

function drawFX() {
  P.fx.forEach(f => {
    const i = idxByDt.get(f.dt); if (i === undefined) return;
    const px = x(i);
    const color = f.grade === 'strong' ? '#f0b429' : f.grade === 'normal' ? '#c9a227' : '#8b98a5';
    ctx.fillStyle = color;
    if (f.mark === 'G') {
      const py = y(f.price) - 10;
      ctx.beginPath(); ctx.moveTo(px, py + 6); ctx.lineTo(px - 4, py); ctx.lineTo(px + 4, py); ctx.fill();
    } else {
      const py = y(f.price) + 10;
      ctx.beginPath(); ctx.moveTo(px, py - 6); ctx.lineTo(px - 4, py); ctx.lineTo(px + 4, py); ctx.fill();
    }
  });
}

function drawPoly(segs, color, width) {
  if (!segs.length) return;
  ctx.beginPath(); ctx.strokeStyle = color; ctx.lineWidth = width;
  segs.forEach((s, k) => {
    const i1 = idxByDt.get(s.sdt), i2 = idxByDt.get(s.edt);
    if (i1 === undefined || i2 === undefined) return;
    if (k === 0) ctx.moveTo(x(i1), y(s.start));
    ctx.lineTo(x(i2), y(s.end));
  });
  ctx.stroke();
}

function drawZS() {
  P.zs.forEach(z => {
    const i1 = idxByDt.get(z.sdt), i2 = idxByDt.get(z.edt);
    if (i1 === undefined || i2 === undefined) return;
    const x1 = x(i1), x2 = x(i2);
    const y1 = y(z.zg), y2 = y(z.zd);
    ctx.fillStyle = 'rgba(123,97,255,0.10)';
    ctx.strokeStyle = 'rgba(123,97,255,0.75)';
    ctx.lineWidth = 1.2;
    ctx.fillRect(x1, y1, Math.max(x2 - x1, 2), Math.max(y2 - y1, 2));
    ctx.strokeRect(x1, y1, Math.max(x2 - x1, 2), Math.max(y2 - y1, 2));
    line(x1, y(z.zz), x2, y(z.zz), 'rgba(123,97,255,0.45)', 1);
    ctx.fillStyle = '#b3a6ff'; ctx.font = '11px sans-serif'; ctx.textAlign = 'left';
    ctx.fillText(z.uid + '  L' + z.level, x1 + 4, y1 - 4);
  });
}

function drawSignals() {
  P.signals.forEach(s => {
    const i = idxByDt.get(s.dt); if (i === undefined) return;
    const px = x(i), py = y(s.price_trigger);
    const buy = s.direction > 0;
    const color = buy ? '#ff7a45' : '#13c2c2';
    // 竖向虚线
    ctx.save();
    ctx.setLineDash([4, 4]);
    line(px, priceTop, px, priceBot, color, 1);
    ctx.restore();
    // 圆点
    ctx.beginPath(); ctx.fillStyle = color;
    ctx.arc(px, py, 5, 0, Math.PI * 2); ctx.fill();
    // 标签
    const label = s.type + ' ' + s.grade;
    ctx.font = 'bold 11px sans-serif';
    const w = ctx.measureText(label).width + 10;
    const lx = px - w / 2;
    const ly = buy ? py + 12 : py - 26;
    ctx.fillStyle = color;
    ctx.fillRect(lx, ly, w, 16);
    ctx.fillStyle = '#0f1419';
    ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    ctx.fillText(label, px, ly + 8);
    ctx.textBaseline = 'alphabetic';
    // 失效价
    ctx.fillStyle = color; ctx.font = '10px sans-serif';
    ctx.fillText('止损 ' + s.price_invalidate, px, buy ? ly + 30 : ly - 6);
  });
}

function drawVolume() {
  const maxV = Math.max(...bars.map(b => b.vol), 1);
  bars.forEach((b, i) => {
    const h = b.vol / maxV * VOL_H;
    ctx.fillStyle = b.close >= b.open ? 'rgba(224,82,82,0.6)' : 'rgba(58,167,109,0.6)';
    ctx.fillRect(x(i) - xw * 0.3, volBot - h, xw * 0.6, h);
  });
  ctx.fillStyle = '#5b6b7a'; ctx.font = '11px sans-serif'; ctx.textAlign = 'left';
  ctx.fillText('VOL', PAD.l + 4, volTop + 12);
}

function drawMACD() {
  const hist = P.hist || [];
  if (!hist.length) return;
  const m = Math.max(...hist.map(Math.abs), 1e-6);
  const zero = (macdTop + macdBot) / 2;
  line(PAD.l, zero, W - PAD.r, zero, '#1f2933', 1);
  hist.forEach((h, i) => {
    const hh = h / m * (MACD_H / 2 - 4);
    ctx.fillStyle = h >= 0 ? 'rgba(224,82,82,0.75)' : 'rgba(58,167,109,0.75)';
    ctx.fillRect(x(i) - xw * 0.3, zero - (h > 0 ? hh : 0), xw * 0.6, Math.abs(hh));
  });
  ctx.fillStyle = '#5b6b7a'; ctx.font = '11px sans-serif'; ctx.textAlign = 'left';
  ctx.fillText('MACD', PAD.l + 4, macdTop + 12);
}

function drawTrendLabels() {
  P.trends.forEach(t => {
    const i1 = idxByDt.get(t.sdt), i2 = idxByDt.get(t.edt);
    if (i1 === undefined || i2 === undefined) return;
    const px = (x(i1) + x(i2)) / 2;
    ctx.fillStyle = t.kind === '上涨' ? '#e05252' : t.kind === '下跌' ? '#3aa76d' : '#8b98a5';
    ctx.font = '12px sans-serif'; ctx.textAlign = 'center';
    ctx.fillText(t.kind, px, priceTop + 14);
  });
}

const VIS = {fx:true, bi:true, xd:true, zs:true, sig:true, trend:true};
const bind = (id, key) => {
  const el = document.getElementById(id);
  el.addEventListener('change', () => { VIS[key] = el.checked; render(); });
};
bind('cb_fx','fx'); bind('cb_bi','bi'); bind('cb_xd','xd');
bind('cb_zs','zs'); bind('cb_sig','sig'); bind('cb_trend','trend');

function render() {
  ctx.clearRect(0, 0, W, H);
  drawGrid();
  drawBars();
  if (VIS.zs) drawZS();
  if (VIS.bi) drawPoly(P.bi, '#f0b429', 1.6);
  if (VIS.xd) drawPoly(P.xd, '#5aa9e6', 3);
  if (VIS.fx) drawFX();
  if (VIS.sig) drawSignals();
  if (VIS.trend) drawTrendLabels();
  drawVolume();
  drawMACD();
}

document.getElementById('btn_csv').addEventListener('click', () => {
  const cols = ['dt','open','high','low','close','vol','bi_dir','bi_power','zs_uid','zs_zg','zs_zd','zs_pos','signals','state'];
  const lines = [cols.join(',')];
  T.forEach(r => {
    lines.push(cols.map(c => {
      let v = r[c];
      if (Array.isArray(v)) v = v.join('|');
      if (v === null || v === undefined) v = '';
      return '"' + String(v).replace(/"/g, '""') + '"';
    }).join(','));
  });
  const blob = new Blob([lines.join('\n')], {type:'text/csv;charset=utf-8'});
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob);
  a.download = 'chan_table.csv';
  a.click();
  URL.revokeObjectURL(a.href);
});

render();

// 表格
const cols = ['dt','open','high','low','close','vol','bi_dir','bi_power','zs_uid','zs_zg','zs_zd','zs_pos','signals','state'];
let html = '<table><thead><tr>' + cols.map(c => '<th>' + c + '</th>').join('') + '</tr></thead><tbody>';
T.forEach(r => {
  html += '<tr>' + cols.map(c => {
    let v = r[c];
    if (Array.isArray(v)) v = v.length ? v.join(',') : '-';
    if (v === null || v === undefined || v === '') v = '-';
    if (typeof v === 'number') v = Math.round(v * 10000) / 10000;
    return '<td>' + v + '</td>';
  }).join('') + '</tr>';
});
html += '</tbody></table>';
document.getElementById('tbl').innerHTML = html;
</script>
</body>
</html>
"""


def main() -> None:
    result = build_demo()
    out = pathlib.Path(__file__).resolve().parent / "chan_demo.html"
    render(result, out)
    print(f"written: {out}")
    print(f"bars={len(result.bars_raw)} fx={len(result.fxs)} bi={len(result.bis)} "
          f"xd={len(result.xds)} zs={len(result.zs_list)} sig={len(result.signals)} "
          f"state={result.state}")


if __name__ == "__main__":
    main()
