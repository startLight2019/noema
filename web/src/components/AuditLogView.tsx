import { useEffect, useState } from "react";
import { Download, RefreshCw, ShieldCheck } from "lucide-react";
import { fetchAuditLogs } from "../api";
import type { AuditEventItem } from "../types";

export function AuditLogView() {
  const [logs, setLogs] = useState<AuditEventItem[]>([]);
  const [actionFilter, setActionFilter] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [loading, setLoading] = useState(false);

  const reload = async () => {
    setLoading(true);
    try {
      const list = await fetchAuditLogs({
        limit: 100,
        action: actionFilter || undefined,
        status: statusFilter || undefined,
      });
      setLogs(list);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    reload().catch(() => {});
  }, [actionFilter, statusFilter]);

  const isSuccess = (s: string) => s === "ok" || s === "completed" || s === "succeeded";
  const okCount = logs.filter((l) => isSuccess(l.status)).length;
  const blockedCount = logs.filter((l) => l.status === "denied" || l.status === "failed").length;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      <section className="turn-card" style={{ marginBottom: 0 }}>
        <div className="turn-header">
          <div>
            <div className="turn-question">企业级查询与导出合规审计台</div>
            <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 4 }}>
              全量记录每次自然语言问数、交互胶囊重算、沙箱分析与 Excel 导出操作的用户角色、命中行策略与数据快照指纹。
            </div>
          </div>
          <div style={{ display: "flex", gap: 8 }}>
            <button className="icon-btn" onClick={() => reload()} disabled={loading}>
              <RefreshCw size={13} /> {loading ? "刷新中…" : "刷新"}
            </button>
            <a className="icon-btn" href="/api/v1/audit/export" style={{ textDecoration: "none" }}>
              <Download size={13} /> 导出审计 Excel
            </a>
          </div>
        </div>

        <div className="pills-bar" style={{ justifyContent: "space-between", marginBottom: 14 }}>
          <div style={{ display: "flex", gap: 14, fontSize: 12 }}>
            <span>
              当前记录：<strong>{logs.length}</strong> 条
            </span>
            <span style={{ color: "var(--governed)" }}>
              <ShieldCheck size={12} style={{ verticalAlign: "-1px", marginRight: 3 }} />
              正常放行：{okCount} 条
            </span>
            <span style={{ color: blockedCount > 0 ? "var(--accent)" : "var(--text-muted)" }}>
              拦截/异常：{blockedCount} 条
            </span>
          </div>

          <div style={{ display: "flex", gap: 8 }}>
            <label className="pill">
              <span style={{ color: "var(--text-muted)" }}>动作</span>
              <select value={actionFilter} onChange={(e) => setActionFilter(e.target.value)}>
                <option value="">全部</option>
                <option value="query">自然语言问数</option>
                <option value="contract_direct">胶囊重算</option>
                <option value="export_xlsx">Excel 导出</option>
                <option value="sandbox">沙箱分析</option>
              </select>
            </label>
            <label className="pill">
              <span style={{ color: "var(--text-muted)" }}>状态</span>
              <select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
                <option value="">全部</option>
                <option value="completed">已完成 (completed)</option>
                <option value="ok">正常 (ok)</option>
                <option value="clarify">待澄清 (clarify)</option>
                <option value="denied">权限拦截 (denied)</option>
                <option value="failed">异常 (failed)</option>
              </select>
            </label>
          </div>
        </div>

        {logs.length === 0 ? (
          <div style={{ textAlign: "center", padding: 24, fontSize: 13, color: "var(--text-muted)" }}>
            暂无审计记录，在问数台或活看板发起查询后将自动留痕。
          </div>
        ) : (
          <div style={{ overflowX: "auto" }}>
            <table className="data-table" style={{ fontSize: 12 }}>
              <thead>
                <tr>
                  <th>时间 (UTC)</th>
                  <th>用户 / 角色</th>
                  <th>动作</th>
                  <th>数据集</th>
                  <th>轨道</th>
                  <th>行数</th>
                  <th>状态</th>
                  <th>命中行策略</th>
                  <th>耗时</th>
                </tr>
              </thead>
              <tbody>
                {logs.map((row) => (
                  <tr key={row.id}>
                    <td className="mono">{row.timestamp.slice(0, 19).replace("T", " ")}</td>
                    <td className="mono">
                      {row.user_id} ({row.roles})
                    </td>
                    <td>{row.action}</td>
                    <td className="mono">{row.dataset || "—"}</td>
                    <td>{row.track || "—"}</td>
                    <td className="mono">{row.row_count}</td>
                    <td>
                      <span
                        className={`badge ${
                          isSuccess(row.status)
                            ? "governed"
                            : row.status === "clarify"
                              ? "exploratory"
                              : "error"
                        }`}
                        style={{ cursor: "default", padding: "2px 7px", fontSize: 11 }}
                      >
                        {row.status}
                      </span>
                    </td>
                    <td className="mono" style={{ maxWidth: 220, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                      {row.row_policies || "无"}
                    </td>
                    <td className="mono">{row.duration_ms}ms</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
