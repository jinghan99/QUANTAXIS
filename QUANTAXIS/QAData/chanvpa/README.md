# QAData/chanvpa — 序列适配

## 职责

把 VPA 校验产出的**前复权日线帧**转成缠论引擎接受的 `RawBar` 序列，并把
“日期类型、身份一致、OHLC 合法、量单位、as_of 边界”这些隐性假设变成显式断言。

不做：取数、复权计算、结构计算、评分、写库。

## 组件与入口

| 函数 | 作用 |
| --- | --- |
| `to_raw_bars(frame, *, security_id, freq="D", volume_unit="shares")` | 帧 → `RawBar` 列表（`dt` 取当日 00:00） |
| `slice_as_of(frame, as_of_date)` | 截取 `date <= as_of`，并要求最后一行等于 `as_of` |
| `assert_series_match(frame, bars, relative_tolerance=1e-6)` | 核对两条序列逐行一致，防漂移 |
| `frame_fingerprint(frame, ndigits=6)` | 来源序列指纹，用于幂等与缓存键 |
| `normalize_security_id(value)` | 统一为 `MARKET:CODE` |

异常统一为 `ChanVpaBarsError`（`status="unavailable"`），调用方必须显式落状态。

## 上游 / 下游

- 上游：`QUANTAXIS.QAData.vpa.validation.prepare_bars`（保证 QFQ、股、日历覆盖）。
- 下游：`QUANTAXIS.QAIndicator.chan.engine.ChanEngine.analyze`；Phase 1 的 `legs` 聚合。

## 执行逻辑

1. 校验 `volume_unit` 必须为 `shares`（拒绝重复换算）；
2. 校验列唯一且完整、非空；
3. 校验 `date` 为 `datetime.date`、严格递增去重；
4. 校验 `security_id` 全部等于请求身份；
5. 校验数值有限为正、OHLC 合法；
6. 生成 `RawBar`（`symbol` 无冒号、`idx` 从 0 开始）。

空数据、非交易日、未来数据、非法 OHLC、身份不符一律失败，**不补数据、不排序修正**。

## 副作用

无数据库、无网络、无文件写入。

## 验证

```bash
/home/jinghan/.venvs/quantaxis/bin/python -m unittest discover -s tests/QAData/chanvpa -t . -v
```

19 项单测覆盖：身份两种写法与非法值、OHLCV/额、`Timestamp` 拒绝、重复/乱序日期、
缺列、空帧、非法 OHLC、非正量额、NaN、非股票单位、as_of 截断与边界、序列漂移、指纹稳定性。

## 已知限制

- 只适配日线；分钟线属 `unsupported`（VPA 的 60 分钟口径另有契约）。
- 不判断停牌与公司行为，这些交给上游 `prepare_bars`。
