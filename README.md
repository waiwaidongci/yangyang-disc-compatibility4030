# 光盘代读驱动兼容判定

宛陵音像馆馆藏迁移间的纯后端工作流。同一光盘换驱动器后以扇区错误率、重试、寻道抖动和读峰速复判，人工按单字段容易漏掉慢退化的样本。给离线复制工位输出带正负边距的读盘分流和复检顺序。

## 目录结构

```text
├── backend/                   构建 FastAPI 服务和后台计算进程
│   ├── migrations/            PostgreSQL 建表脚本，定义用户、数据集、计算任务和审核记录
│   ├── scripts/               装载演示账号和样本数据
│   │   └── seed_demo.py       创建演示用户并导入本项目的样本批次
│   ├── src/                   API 和后台任务共用的 Python 源码
│   │   ├── app.py             FastAPI 应用入口，挂载路由和中间件
│   │   ├── worker.py          后台进程入口，领取并执行队列中的计算任务
│   │   ├── domain/            光盘代读驱动兼容判定的输入约束、算法和样本生成逻辑
│   │   │   ├── contract.py    定义观测字段、取值范围和计算参数
│   │   │   ├── algorithm.py   实现线性支持向量机
│   │   │   └── fixture.py     生成演示用的合成观测数据
│   │   ├── models/            读写 PostgreSQL 中的用户、数据集、任务和审计记录
│   │   ├── routes/            提供登录、数据集导入、任务查询和结果审核接口
│   │   ├── schemas/           校验数据集和计算任务的请求字段
│   │   └── services/          处理数据导入、执行计算，并导出审核通过的结果
│   ├── Dockerfile             构建 API 和后台进程共用的镜像
│   └── requirements.txt       后端 Python 依赖
├── gateway/                   Nginx 入口配置，将 HTTP 请求转发至后端 API
└── docker-compose.yml         配置网关、API、后台进程、PostgreSQL 和 Redis
```

## 本机启动

```bash
cp .env.example .env
docker compose up -d --build --wait
curl --fail http://127.0.0.1:18260/healthz
curl --fail http://127.0.0.1:18260/api/workflow
```

直接访问 API 使用端口 19260，通过网关使用 18260，PostgreSQL 映射至 17760。所有对外端口绑定到回环地址。`/openapi.json` 提供请求与响应结构。Redis、PostgreSQL、API、后台作业和 Nginx 网关各自带健康检查。

首次启动会按 `SEED_DEMO=true` 准备 `drive-compatibility-b17.csv` 的合成观测及三种角色。可在容器里执行 `docker compose exec -T backend python -m scripts.seed_demo` 重跑装载。密码 `Local-disc-2026!` 仅供本地演示。非演示部署应设置独立的 `JWT_SECRET` 和 `POSTGRES_PASSWORD`，禁用 `SEED_DEMO`，并按部署环境配置 TLS。手工清理使用 `docker compose down`。只有明确要清除本地数据时才加 `-v`。

| 用户 | 角色权限 |
|---|---|
| analyst | 导入观测、提交计算、浏览并下载已发布产物 |
| reviewer | 审核门槛、记录最终结论、读取审计、下载已发布产物 |
| reader | 查看观测、运行摘要和已发布产物 |

## 按班次交接

1. 分析员在 08:30 从 `POST /api/auth/login` 获得令牌。
2. 值班员通过 `GET /api/disc-read-probes` 定位 `drive-compatibility-b17.csv`。自有批次通过 `POST /api/disc-read-probes` 以名称和 JSON 行导入。CSV 文件通过 `POST /api/disc-read-probes/csv?name=<文件名>` 上传，请求类型为 `text/csv`。
3. 通过 `POST /api/runs` 提交 `dataset_id` 及可选 `parameters`。重复请求复用 `Idempotency-Key`。
4. 运行从 `queued` 进入 `running`，最终保存 `succeeded` 或 `failed`。使用 `GET /api/runs/{id}` 获取结果。通过 `GET /api/runs/{id}/triage` 分页取得待复核项。
5. 审核员检查 线性支持向量机 指标 `balanced_accuracy`。该成绩来自当批全部盘的**确定性分层五折 out-of-fold 预测**：每盘都由一个未参与拟合该盘的折模型打分，折划分按盘 `id` 排序后以固定种子生成，与记录行序无关。门槛为 ≥ 0.82，低质量输出只能拒绝。
6. 审核员向 `PUT /api/runs/{id}/review` 写入 `approve` 或 `reject` 及说明。批准即登记不可变发布版本（同一批次按 `version` 递增），重复提交相同结论与说明返回原审核。
7. 下游从 `GET /api/runs/{id}/release` 取带输入 SHA-256 与 `version` 的发布清单，并从同前缀的 `release.csv` 获取观测级交付；交班单见 `GET /api/runs/{id}/release/work-plan`。可按版本回读：`GET /api/disc-read-probes/{dataset_id}/releases` 列出版本，`GET /api/disc-read-probes/{dataset_id}/releases/{version}` 取指定版本；`GET /api/releases?dataset_id=...` 跨批次检索。

登录请求样例

```bash
curl --fail http://127.0.0.1:18260/api/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"analyst","password":"Local-disc-2026!"}'
```

后续请求需提供 `Authorization: Bearer <access_token>`。读接口使用 `limit`、`offset` 分页。数据名称在同一工程内唯一，重复上传相同内容返回同一批次 ID。

## 下游接口

批准后可从 `GET /api/runs/{id}/release/work-plan` 获取分流后的交班计划。下游可按 `mode=all|routine|review` 筛选，并以 `limit`（默认 100，最大 1000）和 `offset` 分页；`total` 为当前筛选的总行数，`inspect_total`/`routine_total` 为全量计数。每次分页都返回发布批次 SHA-256 与发布版本号。`GET /api/runs/{id}/release.csv` 导出全部盘（每盘一行，含 OOF 边距、路由、最大贡献通道与折号），不受分页截断。

发布版本按批次顺序编号并持久化于 `release_versions`：`GET /api/disc-read-probes/{dataset_id}/releases` 列出该批所有已批准版本，`GET /api/disc-read-probes/{dataset_id}/releases/{version}` 按版本回读完整发布清单（含全部盘行），`GET /api/releases` 支持 `dataset_id` 过滤。已批准的发布清单在 API 进程内有不可变缓存，配合连接池（`DATABASE_POOL_MAX`，默认 20）支撑年底 5000 盘、16 路并发读取下 p95 < 2 秒。

## 顺序无关与重传幂等

- 批次校验通过后先按盘内唯一 `id` 规范化排序，再计算 SHA-256；仅换行序的重传得到同一校验和与同一批次 ID（同名或异名均去重到原批次）。
- 算法在规范化顺序上以固定种子做分层五折交叉验证：乱序重传、换进程重试或 worker 租约重跑，都会得到逐盘相同的 `compatibility_margin`、`probe_route`、`review`、`largest_margin_contributor`、`fold` 与相同的门槛结论。
- `POST /api/runs` 的 `Idempotency-Key` 按分析员复用；同键同参数返回原运行，同键不同参数返回 409。无键重试会产生新运行，但报告内容一致；每个运行独立审核，批准后各自形成可回读的发布版本。

## 观测与算法

每行均需提供批次内唯一的 `id`。范围、参数默认值和错误由 `/api/workflow` 与 API 共同约束；单标签观测少于 5 条时计算会明确失败。

| 字段 | 输入范围 |
|---|---|
| `c2_errors` | 0–1000 |
| `retry_rate` | 0–1 |
| `seek_jitter_ms` | 0–100 |
| `read_speed_x` | 0.1–72 |
| `accepted` | 0–1 |

调优字段为 `penalty`。可查阅 `backend/src/domain/algorithm.py` 中的确定性五折 out-of-fold 拟合、指标和导出字段：审核成绩与每盘依据均来自未拟合该盘的折模型，报告 `diagnostics.evaluation` 与 `diagnostics.fold_models` 记录方案、种子和各折权重以便审计。`fixture.py` 固定模拟数据随机种子，作业保存输入哈希及算法参数。演示数据用于验证代码和交接流程，门槛为该模拟团队的验收设置。

## 源码

- `backend/src/domain/` 定义观测、算法、复核门槛和样本。
- `backend/src/routes/`、`schemas/`、`services/`、`models/` 分别处理 HTTP、数据结构、业务和查询。
- `backend/tests/` 为顺序无关与 OOF 不变量的回归测试（`cd backend && python -m pytest tests`）。
- `backend/src/worker.py` 执行后台任务。PostgreSQL 保存队列和领取租约，Redis 加速唤醒并执行请求配额。
- `backend/migrations/` 保存数据库约束、发布版本表与批次校验和唯一索引。角色、作业状态及审核枚举同时见 `backend/src/enums.py`。

本地开发可在宿主机运行 Python 3.11。安装 `backend/requirements.txt` 并设置 `DATABASE_URL`、`REDIS_URL`、`JWT_SECRET` 后，在 `backend/` 执行 `uvicorn src.app:app` 及 `python -m src.worker`。也可以直接通过 Compose 验证完整工作流。

License: MIT
