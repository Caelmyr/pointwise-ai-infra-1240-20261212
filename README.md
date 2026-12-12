# NHWatch

城市污水厂在线氨氮仪表零漂诊断与排口许可服务。工程只使用 Python 3.11 标准库，默认数据库为内存 SQLite。

## 本地直接运行

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -p "test_*.py" -v
PYTHONPATH=src python3 -m nhwatch demo
PYTHONPATH=src python3 -m nhwatch demo --strategy conditional
PYTHONPATH=src python3 -m nhwatch bench --items 500
PYTHONPATH=src python3 -m nhwatch fuzz --cases 8
```

`demo` 汇入一个完整批次（B1）和一个缺实验室留样批次（B2），并在补证前后分别展示诊断、签发与排口执行。默认策略为**留池等待**（`strict-hold`）：B2 生成零流量、不可执行的留池预约，排口拒绝；补证到 `0.20` 后签发普通许可并按 `1000 m3/h` 执行。使用 `--strategy conditional` 选择**条件放行**：B2 在补证前签发 600 m3/h、无完整信用的条件许可并允许执行一次，补证后另发普通许可按 `1000 m3/h` 执行。策略一旦选定会持久化，同时作用于复核、签发与执行。

## 策略选择

```bash
PYTHONPATH=src python3 -m nhwatch --db ./nhwatch.db policy --set conditional
PYTHONPATH=src python3 -m nhwatch --db ./nhwatch.db policy
```

策略修订单调递增，规则版本不得回退；也可通过 `GET|POST /v1/policy` 选择或读取。

## 持久化与重开

```bash
PYTHONPATH=src python3 -m nhwatch --db ./nhwatch.db demo
PYTHONPATH=src python3 -m nhwatch --db ./nhwatch.db snapshot B1
```

SQLite 保存读数修订、策略版本、许可、留池预约和排口回执。同一许可只能产生一张回执；重开后策略、许可或预约、证据摘要、校准映射与回执原样可读。

## HTTP API

```bash
PYTHONPATH=src python3 -m nhwatch --db ./nhwatch.db serve --port 24605
curl http://127.0.0.1:24605/healthz
curl http://127.0.0.1:24605/routes
curl "http://127.0.0.1:24605/v1/reviews?batch_id=B2"
```

主要业务端点包括读数接收、诊断、证据复核、许可签发与查询、留池预约查询、策略选择、排口预检/执行和回执查询。签发与执行共用同一账本和业务对象。

## 可选容器

```bash
docker compose up --build
```

Dockerfile 基于 `python:3.11-slim`，不安装第三方包，也不依赖外部数据库或消息队列。
