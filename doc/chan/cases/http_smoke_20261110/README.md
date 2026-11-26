# `/chan/*` 真实 HTTP 烟测记录（2026-11-10）

## 环境

- 后端：`127.0.0.1:18089`（已在运行，`run/start_backend.py --env dev`）
- 数据源：`MONGODB_URI` 指向 `192.168.1.35:27017`（共享 dev/prod）
- 授权：用户确认「A. 授权启动/调用」

## 请求与响应

| # | 请求 | 状态码 | Content-Type | 大小 |
|---|---|---|---|---|
| 1 | `GET /chan/demo` | **200** | `text/html; charset=utf-8` | 58,541 B |
| 2 | `GET /chan/chart?symbol=SH600000&freq=D&start=2024-01-01&end=2024-12-31` | **200** | `application/json; charset=utf-8` | 51,660 B |
| 3 | `GET /chan/table?symbol=SH600000&start=2024-01-01&end=2024-12-31&limit=5` | **200** | `application/json; charset=utf-8` | 1,319 B |
| 4 | `GET /chan/chart?symbol=600000`（非法代码） | **400** | JSON | — |
| 5 | `GET /chan/chart?symbol=SH999999&start=2024-01-01&end=2024-12-31`（无数据） | **503** | JSON | — |

## 响应要点

`chart.json`：

```json
{"meta": {"symbol":"SH600000","freq":"D","state":"available","bars":242,
          "fx_count":78,"bi_count":15,"xd_count":3,"zs_count":3,
          "signal_count":2,"params_hash":"a29b862681c7e4a5"}}
```

`table.json`：

```json
{"meta": {"symbol":"SH600000","params_hash":"a29b862681c7e4a5","state":"available",
          "total":242,"offset":0,"limit":5,"schema_version":1},
 "rows": 5}
```

错误语义：

```json
{"status": "error", "error": "symbol 需形如 SH600000"}
{"status": "unavailable", "error": "SH999999 在 2024-01-01~2024-12-31 无数据（stock_day 覆盖 2020 起）"}
```

## 结论

- 三个只读端点真实链路可用，状态码与业务状态一致；
- 参数错误返回 400、数据缺失返回 503，未把失败渲染成正常空数据；
- 图表与表格使用同一 `params_hash`，图/表同源。

原始响应保存在本目录：`demo.html`、`chart.json`、`table.json`、
`bad_400.json`、`unavailable_503.json`。
