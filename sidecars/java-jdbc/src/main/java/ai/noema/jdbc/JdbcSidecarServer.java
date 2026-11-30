package ai.noema.jdbc;

import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.sql.Connection;
import java.sql.DatabaseMetaData;
import java.sql.DriverManager;
import java.sql.ResultSet;
import java.sql.ResultSetMetaData;
import java.sql.SQLException;
import java.sql.Statement;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.Executors;

/**
 * Minimal zero-dependency Java 17 JDBC Sidecar exposing read-only SQL & metadata endpoints.
 * Designed for enterprise databases (Oracle, Dameng, Kingbase, Hive, Doris) via JDBC drivers.
 */
public final class JdbcSidecarServer {
    private final String jdbcUrl;
    private final String jdbcUser;
    private final String jdbcPassword;
    private final String authToken;
    private final int queryTimeoutSec;

    public JdbcSidecarServer(
            String jdbcUrl, String jdbcUser, String jdbcPassword, String authToken, int queryTimeoutSec) {
        this.jdbcUrl = jdbcUrl;
        this.jdbcUser = jdbcUser;
        this.jdbcPassword = jdbcPassword;
        this.authToken = authToken;
        this.queryTimeoutSec = queryTimeoutSec;
    }

    public static void main(String[] args) throws IOException {
        String jdbcUrl = env("JDBC_URL", "");
        if (jdbcUrl.isEmpty()) {
            throw new IllegalStateException("JDBC_URL environment variable is required.");
        }
        int port = Integer.parseInt(env("SIDECAR_PORT", "18900"));
        int timeout = Integer.parseInt(env("QUERY_TIMEOUT_SEC", "15"));
        JdbcSidecarServer app = new JdbcSidecarServer(
                jdbcUrl, env("JDBC_USER", ""), env("JDBC_PASSWORD", ""), env("NOEMA_SIDECAR_TOKEN", ""), timeout);
        app.start(port);
    }

    public void start(int port) throws IOException {
        HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", port), 0);
        server.createContext("/health", this::handleHealth);
        server.createContext("/v1/query", this::handleQuery);
        server.createContext("/v1/tables", this::handleTables);
        server.setExecutor(Executors.newFixedThreadPool(8));
        server.start();
        System.out.println("Noema JDBC Sidecar listening on 127.0.0.1:" + port);
    }

    private Connection openReadOnlyConnection() throws SQLException {
        Connection conn = jdbcUser.isEmpty()
                ? DriverManager.getConnection(jdbcUrl)
                : DriverManager.getConnection(jdbcUrl, jdbcUser, jdbcPassword);
        try {
            conn.setReadOnly(true);
        } catch (SQLException ignored) {
            // Some legacy JDBC drivers disallow toggling readOnly after connect.
        }
        return conn;
    }

    private boolean authorize(HttpExchange ex) throws IOException {
        if (authToken.isEmpty()) {
            return true;
        }
        String got = ex.getRequestHeaders().getFirst("X-Noema-Token");
        if (authToken.equals(got)) {
            return true;
        }
        sendJson(ex, 401, "{\"error\":\"Unauthorized\"}");
        return false;
    }

    private void handleHealth(HttpExchange ex) throws IOException {
        sendJson(ex, 200, "{\"status\":\"ok\"}");
    }

    private void handleQuery(HttpExchange ex) throws IOException {
        if (!authorize(ex)) {
            return;
        }
        if (!"POST".equalsIgnoreCase(ex.getRequestMethod())) {
            sendJson(ex, 405, "{\"error\":\"Method not allowed\"}");
            return;
        }
        String body = readBody(ex.getRequestBody());
        String sql = extractJsonString(body, "sql");
        if (sql == null || sql.isBlank()) {
            sendJson(ex, 400, "{\"error\":\"Missing sql field\"}");
            return;
        }
        try (Connection conn = openReadOnlyConnection();
             Statement stmt = conn.createStatement()) {
            stmt.setQueryTimeout(queryTimeoutSec);
            try (ResultSet rs = stmt.executeQuery(sql)) {
                ResultSetMetaData meta = rs.getMetaData();
                int colCount = meta.getColumnCount();
                List<String> cols = new ArrayList<>();
                for (int i = 1; i <= colCount; i++) {
                    cols.add(meta.getColumnLabel(i));
                }
                List<Map<String, Object>> rows = new ArrayList<>();
                while (rs.next()) {
                    Map<String, Object> row = new LinkedHashMap<>();
                    for (int i = 1; i <= colCount; i++) {
                        row.put(cols.get(i - 1), rs.getObject(i));
                    }
                    rows.add(row);
                }
                Map<String, Object> resp = new LinkedHashMap<>();
                resp.put("columns", cols);
                resp.put("rows", rows);
                sendJson(ex, 200, toJson(resp));
            }
        } catch (SQLException err) {
            sendJson(ex, 400, toJson(Map.of("error", err.getMessage() == null ? "SQL error" : err.getMessage())));
        }
    }

    private void handleTables(HttpExchange ex) throws IOException {
        if (!authorize(ex)) {
            return;
        }
        String path = ex.getRequestURI().getPath();
        String prefix = "/v1/tables/";
        try (Connection conn = openReadOnlyConnection()) {
            DatabaseMetaData meta = conn.getMetaData();
            if (path.startsWith(prefix) && path.length() > prefix.length()) {
                String tableName = path.substring(prefix.length());
                Set<String> pks = new HashSet<>();
                try (ResultSet pkRs = meta.getPrimaryKeys(null, null, tableName)) {
                    while (pkRs.next()) {
                        pks.add(pkRs.getString("COLUMN_NAME"));
                    }
                }
                List<Map<String, Object>> cols = new ArrayList<>();
                try (ResultSet colRs = meta.getColumns(null, null, tableName, null)) {
                    while (colRs.next()) {
                        String colName = colRs.getString("COLUMN_NAME");
                        Map<String, Object> c = new LinkedHashMap<>();
                        c.put("name", colName);
                        c.put("data_type", colRs.getString("TYPE_NAME"));
                        c.put("nullable", colRs.getInt("NULLABLE") != DatabaseMetaData.columnNoNulls);
                        c.put("primary_key", pks.contains(colName));
                        c.put("comment", colRs.getString("REMARKS") == null ? "" : colRs.getString("REMARKS"));
                        cols.add(c);
                    }
                }
                Map<String, Object> schema = new LinkedHashMap<>();
                schema.put("name", tableName);
                schema.put("comment", "");
                schema.put("columns", cols);
                schema.put("foreign_keys", List.of());
                sendJson(ex, 200, toJson(schema));
                return;
            }
            List<String> tables = new ArrayList<>();
            try (ResultSet rs = meta.getTables(null, null, "%", new String[]{"TABLE", "VIEW"})) {
                while (rs.next()) {
                    tables.add(rs.getString("TABLE_NAME"));
                }
            }
            sendJson(ex, 200, toJson(tables));
        } catch (SQLException err) {
            sendJson(ex, 500, toJson(Map.of("error", err.getMessage() == null ? "Metadata error" : err.getMessage())));
        }
    }

    private static String env(String key, String fallback) {
        String val = System.getenv(key);
        return (val == null || val.isBlank()) ? fallback : val.trim();
    }

    private static String readBody(InputStream in) throws IOException {
        return new String(in.readAllBytes(), StandardCharsets.UTF_8);
    }

    private static void sendJson(HttpExchange ex, int status, String json) throws IOException {
        byte[] bytes = json.getBytes(StandardCharsets.UTF_8);
        ex.getResponseHeaders().set("Content-Type", "application/json; charset=utf-8");
        ex.sendResponseHeaders(status, bytes.length);
        try (OutputStream os = ex.getResponseBody()) {
            os.write(bytes);
        }
    }

    private static String extractJsonString(String json, String key) {
        String token = "\"" + key + "\"";
        int idx = json.indexOf(token);
        if (idx < 0) return null;
        int colon = json.indexOf(':', idx + token.length());
        if (colon < 0) return null;
        int startQuote = json.indexOf('"', colon + 1);
        if (startQuote < 0) return null;
        StringBuilder sb = new StringBuilder();
        for (int i = startQuote + 1; i < json.length(); i++) {
            char c = json.charAt(i);
            if (c == '\\' && i + 1 < json.length()) {
                char next = json.charAt(++i);
                if (next == 'n') sb.append('\n');
                else if (next == 'r') sb.append('\r');
                else if (next == 't') sb.append('\t');
                else sb.append(next);
            } else if (c == '"') {
                return sb.toString();
            } else {
                sb.append(c);
            }
        }
        return null;
    }

    @SuppressWarnings("unchecked")
    private static String toJson(Object value) {
        if (value == null) return "null";
        if (value instanceof Boolean || value instanceof Number) return value.toString();
        if (value instanceof Map<?, ?> map) {
            StringBuilder sb = new StringBuilder("{");
            boolean first = true;
            for (Map.Entry<?, ?> entry : map.entrySet()) {
                if (!first) sb.append(',');
                first = false;
                sb.append(quoteJson(String.valueOf(entry.getKey()))).append(':').append(toJson(entry.getValue()));
            }
            return sb.append('}').toString();
        }
        if (value instanceof List<?> list) {
            StringBuilder sb = new StringBuilder("[");
            for (int i = 0; i < list.size(); i++) {
                if (i > 0) sb.append(',');
                sb.append(toJson(list.get(i)));
            }
            return sb.append(']').toString();
        }
        return quoteJson(String.valueOf(value));
    }

    private static String quoteJson(String s) {
        StringBuilder sb = new StringBuilder("\"");
        for (int i = 0; i < s.length(); i++) {
            char c = s.charAt(i);
            if (c == '"') sb.append("\\\"");
            else if (c == '\\') sb.append("\\\\");
            else if (c == '\n') sb.append("\\n");
            else if (c == '\r') sb.append("\\r");
            else if (c == '\t') sb.append("\\t");
            else sb.append(c);
        }
        return sb.append('"').toString();
    }
}
