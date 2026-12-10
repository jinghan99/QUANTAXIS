# 《股市极客思考录》读书笔记与因子清单

本目录是对电子书 **《股市极客思考录：十年磨一剑之龙头股战法揭秘（升级版）》**（彭道富著，海天出版社，2017，ISBN 978-7-5507-2014-5）的结构化整理，以及在 QUANTAXIS 现有数据底座上的可落地量化因子设计。

## 文档清单

| 文件 | 内容 | 状态 |
| --- | --- | --- |
| [01-读书笔记](01-股市极客思考录-读书笔记.md) | 按章输出的结构化要点、思维导图大纲、速查卡、批判性说明 | 已完成 |
| [02-量化因子清单](02-龙头战法-量化因子清单.md) | 龙头股识别 / 顶部信号 / 第二春 的可计算因子、数据可得性、落地路线 | 已完成（设计稿，未回测） |

## 来源与提取方式（只读）

- 源文件：`/vol2/1000/fn/book/龙头战法/股市极客思考录.epub`
- 提取：在 `/tmp` 解压 EPUB，按 `EPUB/chap_01.xhtml` ~ `chap_16.xhtml` 抽取正文，未修改源文件。
- 体量：16 个章节文件，约 29.8 万汉字，130 余张 K 线/分时截图。
- 文本质量：扫描 OCR 转制，存在错字（如“干年磨一剑”应为“十年”、“利性于一身”漏“暴”），引用数据需以原书图表为准。

可复现的只读提取命令：

```bash
cd /tmp && rm -rf epub_analysis && mkdir epub_analysis && cd epub_analysis
unzip -o -q "/vol2/1000/fn/book/龙头战法/股市极客思考录.epub"
python3 - <<'PY'
import re, glob, html
for f in sorted(glob.glob('EPUB/chap_*.xhtml')):
    body = open(f, encoding='utf-8').read()
    body = re.sub(r'<head.*?</head>', '', body, flags=re.S)
    body = re.sub(r'<(p|div|h[1-6]|br|li|tr)[^>]*>', '\n', body)
    text = html.unescape(re.sub(r'<[^>]+>', '', body))
    text = re.sub(r'\n\s*\n+', '\n', text).strip()
    print(f, len(text))
PY
```

## 边界声明

- 本目录是**读书笔记与因子设计**，不包含策略代码实现，不构成收益承诺。
- 因子清单中的“可得性”依据当前仓库真实字段只读核对，不代表已在库中采集完整。
- 所有因子均未做样本外回测；落地前必须按文档第 7、8 节处理前视偏差与可交易性。
- 本目录新增不改变任何业务代码、数据库结构或采集任务。

## 维护

- 创建日期：2026-12-09
- 适用版本：QUANTAXIS `2.1.0.alpha2`，`dev` 分支
