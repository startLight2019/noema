import { useEffect, useState } from "react";
import { ShieldCheck, TrendingUp } from "lucide-react";
import { computeDefaultPeriods, runWhyInvestigation } from "../api";
import type { DatasetMeta, WhyReport } from "../types";

export interface WhyPrefill {
  metric?: string;
  baseStart?: string;
  baseEnd?: string;
  currStart?: string;
  currEnd?: string;
  seq: number;
}

export function WhyPanel({
  dataset,
  prefill,
  latestTs,
  isDemoWorkspace = false,
  onGoStudio,
  onEnableDemo,
}: {
  dataset: DatasetMeta | undefined;
  prefill?: WhyPrefill | null;
  latestTs?: string | null;
  isDemoWorkspace?: boolean;
  onGoStudio?: () => void;
  onEnableDemo?: () => void;
}) {
  const additiveMetrics = dataset?.metrics.filter((m) => m.additive) ?? [];
  const defaults = computeDefaultPeriods(dataset?.name, latestTs);
  const [metric, setMetric] = useState(prefill?.metric || additiveMetrics[0]?.name || "");
  const [baseStart, setBaseStart] = useState(prefill?.baseStart || defaults.baseStart);
  const [baseEnd, setBaseEnd] = useState(prefill?.baseEnd || defaults.baseEnd);
  const [currStart, setCurrStart] = useState(prefill?.currStart || defaults.currStart);
  const [currEnd, setCurrEnd] = useState(prefill?.currEnd || defaults.currEnd);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [report, setReport] = useState<WhyReport | null>(null);

  useEffect(() => {
    if (!dataset) {
      setReport(null);
      setError(null);
      return;
    }
    const candidates = dataset.metrics.filter((m) => m.additive);
    if (candidates.length > 0 && !candidates.some((m) => m.name === metric)) {
      setMetric(candidates[0].name);
    }
    if (!prefill) {
      const next = computeDefaultPeriods(dataset.name, latestTs);
      setBaseStart(next.baseStart);
      setBaseEnd(next.baseEnd);
      setCurrStart(next.currStart);
      setCurrEnd(next.currEnd);
    }
  }, [dataset, metric, prefill, latestTs]);

  useEffect(() => {
    if (!prefill) return;
    if (prefill.metric && additiveMetrics.some((m) => m.name === prefill.metric)) {
      setMetric(prefill.metric);
    }
    if (prefill.baseStart) setBaseStart(prefill.baseStart);
    if (prefill.baseEnd) setBaseEnd(prefill.baseEnd);
    if (prefill.currStart) setCurrStart(prefill.currStart);
    if (prefill.currEnd) setCurrEnd(prefill.currEnd);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [prefill?.seq]);

  if (!dataset) {
    return (
      <div className="turn-card">
        <h2 className="turn-question">多步“Why”根因调查引擎</h2>
        <p style={{ fontSize: 13, color: "var(--text-muted)", margin: "8px 0 14px", lineHeight: 1.6 }}>
          当前工作区尚未发布业务语义模型，无法执行多维归因拆解。请先在「治理台 → 数据接入」完成数据库接入与建模发布，或先启用隔离演示沙箱体验。
        </p>
        <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
          {onGoStudio && (
            <button type="button" className="send-btn" onClick={onGoStudio}>
              前往数据接入与建模
            </button>
          )}
          {!isDemoWorkspace && onEnableDemo && (
            <button
              type="button"
              className="icon-btn"
              style={{ borderColor: "var(--governed)", color: "var(--governed)", fontWeight: 600 }}
              onClick={onEnableDemo}
            >
              一键试用演示沙箱
            </button>
          )}
        </div>
      </div>
    );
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
            <h2 className="turn-question">多步“Why”根因调查引擎</h2>
            <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 4 }}>
              自动遍历全部非时间维度执行受控下钻归因，并逐条复算加法守恒。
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
          <div className="pill" role="group" aria-label="基期时间范围">
            <span style={{ color: "var(--text-muted)" }}>基期</span>
            <input type="date" aria-label="基期开始日期" value={baseStart} onChange={(e) => setBaseStart(e.target.value)} />
            <span>~</span>
            <input type="date" aria-label="基期结束日期" value={baseEnd} onChange={(e) => setBaseEnd(e.target.value)} />
          </div>
          <div className="pill" role="group" aria-label="本期时间范围">
            <span style={{ color: "var(--text-muted)" }}>本期</span>
            <input type="date" aria-label="本期开始日期" value={currStart} onChange={(e) => setCurrStart(e.target.value)} />
            <span>~</span>
            <input type="date" aria-label="本期结束日期" value={currEnd} onChange={(e) => setCurrEnd(e.target.value)} />
          </div>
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
              {report.all_claims_verified ? "✓ 复算校验全部通过" : "复算异常"}
            </span>
          </div>

          <div className="why-kpi-grid">
            <div className="why-kpi-item">
              <div style={{ fontSize: 12, color: "var(--text-muted)" }}>基期总额</div>
              <div className="mono" style={{ fontSize: 18, fontWeight: 700, marginTop: 4 }}>
                {report.overall.previous.toLocaleString()}
              </div>
            </div>
            <div className="why-kpi-item">
              <div style={{ fontSize: 12, color: "var(--text-muted)" }}>本期总额</div>
              <div className="mono" style={{ fontSize: 18, fontWeight: 700, marginTop: 4 }}>
                {report.overall.current.toLocaleString()}
              </div>
            </div>
            <div className="why-kpi-item">
              <div style={{ fontSize: 12, color: "var(--text-muted)" }}>净变动</div>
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

          {report.breakdowns.map((bd) => {
            const dimAlias = dataset.dimensions.find((d) => d.name === bd.dimension)?.aliases[0];
            const dimTitle = dimAlias && dimAlias !== bd.dimension ? `${dimAlias} (${bd.dimension})` : bd.dimension;
            const maxAbsDelta = Math.max(
              1,
              ...bd.attribution.rows.map((item) => Math.abs(item.delta)),
            );
            return (
              <div key={bd.dimension} style={{ marginTop: 14 }}>
                <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 6 }}>
                  <strong style={{ fontSize: 13 }}>
                    按维度 [{dimTitle}] 拆解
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
                      <th className="num">基期</th>
                      <th className="num">本期</th>
                      <th className="num">贡献差值 Δ</th>
                      <th className="num">占净变化</th>
                    </tr>
                  </thead>
                  <tbody>
                    {bd.attribution.rows.map((r) => {
                      const pctWidth = Math.min(50, Math.round((Math.abs(r.delta) / maxAbsDelta) * 50));
                      const pos = r.delta >= 0;
                      return (
                        <tr key={r.group}>
                          <td>{r.group}</td>
                          <td className="mono num">{r.base.toLocaleString()}</td>
                          <td className="mono num">{r.current.toLocaleString()}</td>
                          <td className="mono num">
                            <div className="delta-cell">
                              <div className="delta-bar-track" aria-hidden="true">
                                <span className="delta-bar-axis" />
                                <span
                                  className={`delta-bar-fill ${pos ? "pos" : "neg"}`}
                                  style={
                                    pos
                                      ? { left: "50%", width: `${pctWidth}%` }
                                      : { right: "50%", width: `${pctWidth}%` }
                                  }
                                />
                              </div>
                              <span
                                className="delta-val"
                                style={{
                                  color: pos ? "var(--governed)" : "var(--accent)",
                                  fontWeight: 600,
                                }}
                              >
                                {pos ? "+" : ""}
                                {r.delta.toLocaleString()}
                              </span>
                            </div>
                          </td>
                          <td className="mono num">
                            {r.share_of_net_delta !== null
                              ? `${(r.share_of_net_delta * 100).toFixed(1)}%`
                              : "—"}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
