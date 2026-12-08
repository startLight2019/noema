# Noema 生产部署与沙箱准备手册

本文档面向生产与预发环境部署，覆盖服务启动、Python 深度分析沙箱准备、数据持久化、可观测性隔离及异构数仓 JDBC Sidecar。

---

## 1. 部署拓扑概览

- **主服务（`noema`）**：FastAPI + 静态 Web 前端（`web/dist`）+ 确定性治理内核 + AG-UI SSE 流式接口 + MCP Server。默认监听 `8088`。
- **分析沙箱（`noema-sandbox:local`）**：生产态执行 20% 开放式 Python 深度分析时的强隔离容器（`--network=none`、`--read-only`、`--memory=512m`、`--cpus=1`、`--pids-limit=64`）。**生产态严禁静默回退到宿主机子进程**。
- **元数据持久化**：默认 SQLite（单副本挂载卷 `/app/data`）；多副本或高可用审计/会话场景支持通过 `NOEMA_PG_DSN` 切换 PostgreSQL。
- **可选 JDBC Sidecar**：接入 Oracle / 达梦 / Hive / Doris 时通过 Docker Compose `--profile jdbc` 启用。

---

## 2. 沙箱镜像构建与验证（生产必备）

`src/noema/sandbox/runner.py` 在 `SandboxPolicy(env="production")` 下通过宿主机或挂载的 Docker / Podman 守护进程拉起一次性容器执行分析代码。上线前必须完成以下步骤：

### 2.1 构建沙箱镜像

在仓库根目录执行：

```bash
docker build -t noema-sandbox:local -f src/noema/sandbox/Dockerfile src/noema/sandbox
```

默认镜像基于 `python:3.12-slim`，以非 root 用户 `noema` 运行，并预装 `openpyxl`。若业务需要 `pandas` / `numpy` / `scipy`，请在企业私有镜像仓库基于 `src/noema/sandbox/Dockerfile` 扩展后，将自定义镜像名配置到 `SandboxPolicy.docker_image`。

### 2.2 校验容器隔离红线

上线前执行一次最小冒烟，确认无网、只读根文件系统、工作目录读写边界均正常：

```bash
mkdir -p /tmp/noema-sb-in /tmp/noema-sb-out
echo '[{"region":"华东","revenue":100}]' > /tmp/noema-sb-in/snapshot.json
cat <<'EOF' > /tmp/noema-sb-script.py
import json
from pathlib import Path
rows = json.loads(Path("/workspace/input/snapshot.json").read_text(encoding="utf-8"))
Path("/workspace/output/result.json").write_text(
    json.dumps({"total": sum(r["revenue"] for r in rows)}), encoding="utf-8"
)
EOF

docker run --rm --network=none --read-only --memory=512m --cpus=1 --pids-limit=64 \
  -v /tmp/noema-sb-in:/workspace/input:ro \
  -v /tmp/noema-sb-script.py:/workspace/run_analysis.py:ro \
  -v /tmp/noema-sb-out:/workspace/output:rw \
  -w /workspace noema-sandbox:local python /workspace/run_analysis.py

cat /tmp/noema-sb-out/result.json
rm -rf /tmp/noema-sb-in /tmp/noema-sb-out /tmp/noema-sb-script.py
```

预期输出：`{"total": 100}`。

### 2.3 安全策略说明

| 参数 | 默认值 | 说明 |
| --- | --- | --- |
| `env` | `production` | 必须使用 Docker 或 Podman；检测不到运行时直接抛出 `RuntimeError`，不回退宿主机 |
| `allow_local_dev` | `False` | 仅在 `env="development"` 且显式设为 `True` 时允许本地子进程执行 |
| `docker_image` | `noema-sandbox:local` | 建议生产环境使用带摘要（`@sha256:...`）的不可变私有镜像 |
| `timeout_seconds` | `15`（范围 `1..120`） | 单次分析执行硬超时，防止死循环耗尽 CPU |
| `memory_limit` | `512m` | 容器内存硬上限，配合 `--pids-limit=64` 防止 fork 炸弹 |

> 若主服务本身运行在容器内，需要调用宿主机 Docker 沙箱时，建议在专用隔离节点通过受控 Docker Socket 代理（如只允许 `containers/create|start|wait|delete` 的最小权限代理）或独立 Podman Rootless 服务暴露，避免直接把高权限 `/var/run/docker.sock` 裸露给公网进程。

---

## 3. Docker Compose 一键启动

```bash
cp .env.example .env
# 编辑 .env 配置业务库 URL、大模型 API Key、鉴权密钥与限流参数
docker compose up -d --build
```

启用异构数仓 JDBC Sidecar（需将厂商驱动 `.jar` 放入 `sidecars/java-jdbc/drivers/`）：

```bash
docker compose --profile jdbc up -d --build
```

---

## 4. 关键生产环境变量

| 变量 | 推荐生产配置 | 说明 |
| --- | --- | --- |
| `NOEMA_HOST` / `NOEMA_PORT` | `0.0.0.0` / `8088` | 服务监听地址与端口 |
| `NOEMA_JWT_SECRET` | ≥ 32 字节随机密钥 | 签名/校验用户登录与嵌入免登录令牌 |
| `NOEMA_RATE_LIMIT_PER_MIN` | `60`（按需调整） | 查询入口按用户滑动窗口限流（`0` 表示关闭） |
| `NOEMA_PG_DSN` | `postgresql+psycopg://...` | 配置后自动将审计日志（`AuditSink`）与对话会话（`SessionStore`）切至 PostgreSQL |
| `NOEMA_DATASOURCE_URL` | 业务只读账号 DSN | 强烈建议业务数据库仅授予 `SELECT` 最小只读权限 |
| `NOEMA_LLM_BASE_URL` / `NOEMA_LLM_API_KEY` / `NOEMA_LLM_MODEL` | 生产模型网关 | 兼容标准 OpenAI Chat Completions 协议 |

---

## 5. 反向代理与 `/metrics` 隔离基线

`/metrics` 遵循 Prometheus 文本协议（`text/plain; version=0.0.4`），默认不挂业务用户鉴权，**生产环境必须在反向代理层限制仅内网监控段可访问**。Nginx 参考配置：

```nginx
server {
    listen 443 ssl http2;
    server_name noema.example.com;

    # 限制 Prometheus 指标仅允许内网监控抓取
    location = /metrics {
        allow 10.0.0.0/8;
        allow 127.0.0.1;
        deny all;
        proxy_pass http://127.0.0.1:8088/metrics;
    }

    # SSE 流式问数需关闭缓冲
    location /api/v1/ {
        proxy_pass http://127.0.0.1:8088;
        proxy_http_version 1.1;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_buffering off;
        proxy_cache off;
        proxy_read_timeout 300s;
    }

    location / {
        proxy_pass http://127.0.0.1:8088;
        proxy_set_header Host $host;
    }
}
```

---

## 6. 上线前核对清单

- [ ] 业务数据库账号已验证为纯只读权限（`INSERT/UPDATE/DELETE/DDL` 均被数据库拒绝）。
- [ ] 已构建并冒烟验证 `noema-sandbox:local` 镜像。
- [ ] 已替换默认 `NOEMA_JWT_SECRET`，并配置 `NOEMA_RATE_LIMIT_PER_MIN`。
- [ ] 多副本部署已配置 `NOEMA_PG_DSN`，避免各副本 SQLite 状态脑裂。
- [ ] 反向代理已拦截公网对 `/metrics` 的访问，并为 `/api/v1/` 关闭响应缓冲以保证 SSE 实时流式推送。
