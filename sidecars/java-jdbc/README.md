# Noema Java JDBC Sidecar

纯 JDK 17 零第三方框架依赖的轻量只读 JDBC 代理服务，用于让 Python 版 Noema 内核接入企业级异构数据源（Oracle、达梦 DM8、人大金仓 KingbaseES、Apache Hive、Apache Doris 等）。

## 编译与启动

```bash
mkdir -p build
javac -d build src/main/java/ai/noema/jdbc/JdbcSidecarServer.java

JDBC_URL="jdbc:oracle:thin:@//host:1521/orcl" \
JDBC_USER="readonly_user" \
JDBC_PASSWORD="secret" \
NOEMA_SIDECAR_TOKEN="your-internal-token" \
SIDECAR_PORT=18900 \
java -cp "build:drivers/*" ai.noema.jdbc.JdbcSidecarServer
```

## 在 Python 侧对接

```python
from noema.adapters.datasources import HttpJdbcDatasourceAdapter

adapter = HttpJdbcDatasourceAdapter(
    "http://127.0.0.1:18900",
    dialect="postgres",
    api_token="your-internal-token",
)
```
