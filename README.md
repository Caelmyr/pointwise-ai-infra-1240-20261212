# NHWatch

城市污水厂在线氨氮仪表零漂诊断与排口许可服务。工程只使用 Python 3.11 标准库，默认数据库为内存 SQLite。

## 本地直接运行

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -p "test_*.py" -v
PYTHONPATH=src python3 -m nhwatch demo
PYTHONPATH=src python3 -m nhwatch bench --items 500
PYTHONPATH=src python3 -m nhwatch fuzz --cases 8
```

`demo` 汇入一个完整批次和一个缺实验室留样批次。完整批次可以签发普通许可并按指定流量执行；缺证批次保留零水校正值、通道原始值、证据摘要和保守上界，但当前基线不会签发可执行许可。

## 持久化与重开

```bash
PYTHONPATH=src python3 -m nhwatch --db ./nhwatch.db demo
PYTHONPATH=src python3 -m nhwatch --db ./nhwatch.db snapshot B1
```

SQLite 保存读数修订、策略版本、许可和排口回执。同一许可只能产生一张回执。

## HTTP API

```bash
PYTHONPATH=src python3 -m nhwatch --db ./nhwatch.db serve --port 24605
curl http://127.0.0.1:24605/healthz
curl http://127.0.0.1:24605/routes
curl "http://127.0.0.1:24605/v1/reviews?batch_id=B2"
```

主要业务端点包括读数接收、诊断、证据复核、许可签发与查询、排口执行和回执查询。签发与执行共用同一账本和业务对象。

## 可选容器

```bash
docker compose up --build
```

Dockerfile 基于 `python:3.11-slim`，不安装第三方包，也不依赖外部数据库或消息队列。
