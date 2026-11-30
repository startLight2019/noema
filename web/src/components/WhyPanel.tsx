import { useEffect, useState } from "react";
import { ShieldCheck, TrendingUp } from "lucide-react";
import { runWhyInvestigation } from "../api";
import type { DatasetMeta, WhyReport } from "../types";

export function WhyPanel({ dataset }: { dataset: DatasetMeta | undefined }) {
  const additiveMetrics = dataset?.metrics.filter((m) => m.additive) ?? [];
  const isFreshSupply = dataset?.name === "sale_detail";
  const [metric, setMetric] = useState(additiveMetrics[0]?.name || "gmv");
  const [baseStart, setBaseStart] = useState(isFreshSupply ? "2026-09-01" : "2026-01-01");
  const [baseEnd, setBaseEnd] = useState(isFreshSupply ? "2026-09-30" : "2026-02-28");
  const [currStart, setCurrStart] = useState(isFreshSupply ? "2026-10-01" : "2026-03-01");
  const [currEnd, setCurrEnd] = useState(isFreshSupply ? "2026-10-31" : "2026-04-30");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [report, setReport] = useState<WhyReport | null>(null);

  useEffect(() => {
    if (!dataset) return;
    const candidates = dataset.metrics.filter((m) => m.additive);
    if (candidates.length > 0 && !candidates.some((m) => m.name === metric)) {
      setMetric(candidates[0].name);
    }
    if (dataset.name === "sale_detail") {
      setBaseStart("2026-09-01");
      setBaseEnd("2026-09-30");
      setCurrStart("2026-10-01");
      setCurrEnd("2026-10-31");
    }
  }, [dataset, metric]);

  if (!dataset) {
    return <div className="turn-card">正在加载语义数据集…</div>;
  }

  const handleRun = async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await runWhyInvestigation({
        dataset: dataset.name,
        metric,
        base_period: { start: baseStart, end: baseEnd },
        current_period: { start: currStart, end: currEnd },
      });
      setReport(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "归因调查失败");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div className="turn-card">
        <div className="turn-header">
          <div>
            <div className="turn-question">多步“Why”根因调查引擎</div>
            <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 4 }}>
              自动遍历全部非时间维度执行受控下钻归因，并逐条复算加法守恒（Claims Verification）。
            </div>
          </div>
          <button className="send-btn" onClick={handleRun} disabled={loading}>
            <TrendingUp size={13} style={{ marginRight: 5, verticalAlign: "-2px" }} />
            {loading ? "调查中…" : "开始归因调查"}
          </button>
        </div>

        <div className="pills-bar" style={{ marginBottom: 0 }}>
          <label className="pill">
            <span style={{ color: "var(--text-muted)" }}>可加指标</span>
            <select value={metric} onChange={(e) => setMetric(e.target.value)}>
              {additiveMetrics.map((m) => (
                <option key={m.name} value={m.name}>
                  {m.label} ({m.name})
                </option>
              ))}
            </select>
          </label>
          <label className="pill">
            <span style={{ color: "var(--text-muted)" }}>基期</span>
            <input type="date" value={baseStart} onChange={(e) => setBaseStart(e.target.value)} />
            <span>~</span>
            <input type="date" value={baseEnd} onChange={(e) => setBaseEnd(e.target.value)} />
          </label>
          <label className="pill">
            <span style={{ color: "var(--text-muted)" }}>本期</span>
            <input type="date" value={currStart} onChange={(e) => setCurrStart(e.target.value)} />
            <span>~</span>
            <input type="date" value={currEnd} onChange={(e) => setCurrEnd(e.target.value)} />
          </label>
        </div>

        {error && (
          <div
            style={{
              marginTop: 12,
              padding: "8px 12px",
              borderRadius: 8,
              background: "var(--accent-soft)",
              color: "var(--accent)",
              fontSize: 13,
            }}
          >
            {error}
          </div>
        )}
      </div>

      {report && (
        <div className="turn-card">
          <div className="turn-header">
            <span className="turn-question">{report.narrative_summary}</span>
            <span className={`badge ${report.all_claims_verified ? "governed" : "error"}`}>
              <ShieldCheck size={13} />
              {report.all_claims_verified ? "✓ Claims 复算全部通过" : "复算异常"}
            </span>
          </div>

          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fit, minmax(160px, 1fr))",
              gap: 10,
              marginBottom: 16,
            }}
          >
            <div className="sql-block">
              <div style={{ fontSize: 11, color: "var(--text-muted)" }}>基期总额</div>
              <div className="mono" style={{ fontSize: 18, fontWeight: 700, marginTop: 4 }}>
                {report.overall.previous.toLocaleString()}
              </div>
            </div>
            <div className="sql-block">
              <div style={{ fontSize: 11, color: "var(--text-muted)" }}>本期总额</div>
              <div className="mono" style={{ fontSize: 18, fontWeight: 700, marginTop: 4 }}>
                {report.overall.current.toLocaleString()}
              </div>
            </div>
            <div className="sql-block">
              <div style={{ fontSize: 11, color: "var(--text-muted)" }}>净变动</div>
              <div
                className="mono"
                style={{
                  fontSize: 18,
                  fontWeight: 700,
                  marginTop: 4,
                  color: report.overall.delta >= 0 ? "var(--governed)" : "var(--accent)",
                }}
              >
                {report.overall.delta >= 0 ? "+" : ""}
                {report.overall.delta.toLocaleString()}
              </div>
            </div>
          </div>

          {report.breakdowns.map((bd) => (
            <div key={bd.dimension} style={{ marginTop: 14 }}>
              <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 6 }}>
                <strong style={{ fontSize: 13 }}>
                  按维度 [{bd.dimension}] 拆解
                  {bd.dimension === report.primary_driver_dimension ? " · 主解释维度" : ""}
                </strong>
                <span className="mono" style={{ fontSize: 12, color: "var(--text-muted)" }}>
                  ΣΔ = {bd.attribution.total_delta.toLocaleString()}
                </span>
              </div>
              <table className="data-table">
                <thead>
                  <tr>
                    <th>分组</th>
                    <th>基期</th>
                    <th>本期</th>
                    <th>贡献差值 Δ</th>
                    <th>占净变化</th>
                  </tr>
                </thead>
                <tbody>
                  {bd.attribution.rows.map((r) => (
                    <tr key={r.group}>
                      <td>{r.group}</td>
                      <td className="mono">{r.base.toLocaleString()}</td>
                      <td className="mono">{r.current.toLocaleString()}</td>
                      <td
                        className="mono"
                        style={{
                          color: r.delta >= 0 ? "var(--governed)" : "var(--accent)",
                          fontWeight: 600,
                        }}
                      >
                        {r.delta >= 0 ? "+" : ""}
                        {r.delta.toLocaleString()}
                      </td>
                      <td className="mono">
                        {r.share_of_net_delta !== null
                          ? `${(r.share_of_net_delta * 100).toFixed(1)}%`
                          : "—"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
