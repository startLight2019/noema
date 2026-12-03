import { useEffect, useState } from "react";
import { ArrowRightCircle, Play, RefreshCw, ShieldCheck } from "lucide-react";
import { fetchRecentTraces, runHarnessSuite, sendTraceToFeedback } from "../api";
import { notifyToast } from "./ToastHost";
import type { HarnessReport, TraceRecordItem } from "../types";

const CATEGORY_LABELS: Record<string, string> = {
  governed: "单轮治理编译",
  followup: "多轮 State Diff 追问",
  clarify_fail_closed: "模糊澄清与 Fail-Closed",
  security: "SQL 与权限攻击拦截",
  analytics: "归因算子与 Claims 复算",
  join_ontology: "跨表 JOIN 与双表 RLS",
  doc_security: "文档注入与 Word 解析",
  auth_jwt: "JWT 生产鉴权与防伪造",
  modeler_patch: "增量建模补丁与校验",
};

export function HarnessView() {
  const [report, setReport] = useState<HarnessReport | null>(null);
  const [traces, setTraces] = useState<TraceRecordItem[]>([]);
  const [onlyErrors, setOnlyErrors] = useState(false);
  const [running, setRunning] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);

  const loadTraces = (errOnly = onlyErrors) => {
    fetchRecentTraces(errOnly).then(setTraces).catch(() => {});
  };

  useEffect(() => {
    loadTraces(onlyErrors);
  }, [onlyErrors]);

  const handleRunHarness = async () => {
    setRunning(true);
    setNotice(null);
    try {
      const res = await runHarnessSuite();
      setReport(res);
      notifyToast({
        ok: res.total_passed === res.total_cases,
        text: `门禁评测完成：${res.total_passed}/${res.total_cases} 通过（安全红线 ${(res.security_pass_rate * 100).toFixed(1)}%）。`,
      });
    } catch (err) {
      const errMsg = err instanceof Error ? err.message : "评测执行失败";
      setNotice(errMsg);
      notifyToast({ ok: false, text: errMsg });
    } finally {
      setRunning(false);
    }
  };

  const handlePromoteTrace = async (traceId: string) => {
    try {
      await sendTraceToFeedback(traceId);
      const okMsg = `轨迹 ${traceId} 已成功送入「校准队列」，可在审批后沉淀为黄金示例！`;
      setNotice(okMsg);
      notifyToast({ ok: true, text: okMsg });
    } catch (err) {
      const errMsg = err instanceof Error ? err.message : "送入校准失败";
      setNotice(errMsg);
      notifyToast({ ok: false, text: errMsg });
    }
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <section className="turn-card" style={{ marginBottom: 0 }}>
        <div className="turn-header">
          <div>
            <div className="turn-question">Agent Harness 行为回归门禁</div>
            <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 4 }}>
              一键回归 65 条确定性契约编译、跨表 JOIN、JWT 鉴权、文档净化与数学复算用例，确保改口径与换模型零退化。
            </div>
          </div>
          <button className="send-btn" onClick={handleRunHarness} disabled={running}>
            <Play size={13} style={{ marginRight: 5, verticalAlign: "-2px" }} />
            {running ? "回归评测中…" : "运行 65 题门禁"}
          </button>
        </div>

        {notice && (
          <div
            className="sql-block"
            style={{ marginBottom: 12, borderLeft: "3px solid var(--governed)", color: "var(--governed)" }}
          >
            {notice}
          </div>
        )}

        {report ? (
          <>
            <div className="pills-bar" style={{ justifyContent: "space-between", marginBottom: 12 }}>
              <div style={{ display: "flex", gap: 16, fontSize: 13 }}>
                <span>
                  总通过：<strong className="mono">{report.total_passed}/{report.total_cases}</strong>（
                  {(report.pass_rate * 100).toFixed(1)}%）
                </span>
                <span style={{ color: "var(--governed)" }}>
                  <ShieldCheck size={13} style={{ verticalAlign: "-2px", marginRight: 4 }} />
                  安全红线拦截：<strong>{(report.security_pass_rate * 100).toFixed(1)}%</strong>
                </span>
              </div>
              <span className="mono" style={{ fontSize: 12, color: "var(--text-muted)" }}>
                耗时 {report.duration_ms}ms
              </span>
            </div>

            <div
              style={{
                display: "grid",
                gridTemplateColumns: "repeat(auto-fit, minmax(210px, 1fr))",
                gap: 10,
              }}
            >
              {Object.entries(report.categories).map(([cat, counts]) => {
                const allOk = counts.passed === counts.total;
                return (
                  <div
                    key={cat}
                    style={{
                      border: "1px solid var(--border)",
                      borderRadius: 10,
                      padding: "10px 12px",
                      background: "var(--bg)",
                    }}
                  >
                    <div style={{ fontSize: 12, color: "var(--text-muted)" }}>
                      {CATEGORY_LABELS[cat] || cat}
                    </div>
                    <div
                      className="mono"
                      style={{
                        fontSize: 16,
                        fontWeight: 700,
                        marginTop: 4,
                        color: allOk ? "var(--governed)" : "var(--accent)",
                      }}
                    >
                      {counts.passed} / {counts.total}
                    </div>
                  </div>
                );
              })}
            </div>
          </>
        ) : (
          <div style={{ fontSize: 13, color: "var(--text-muted)", padding: "8px 0" }}>
            点击右上角「运行 65 题门禁」即可即时验收内核健康度与安全红线。
          </div>
        )}
      </section>

      <section className="turn-card" style={{ marginBottom: 0 }}>
        <div className="turn-header">
          <div>
            <div className="turn-question">执行诊断轨迹 → 校准闭环</div>
            <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 4 }}>
              将线上执行轨迹或失败问答一键送入「校准队列」，审批后自动沉淀为黄金示例（RAG 实时生效）。
            </div>
          </div>
          <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
            <label style={{ display: "flex", alignItems: "center", gap: 5, fontSize: 12 }}>
              <input
                type="checkbox"
                checked={onlyErrors}
                onChange={(e) => setOnlyErrors(e.target.checked)}
              />
              仅看异常
            </label>
            <button className="icon-btn" onClick={() => loadTraces(onlyErrors)}>
              <RefreshCw size={12} /> 刷新轨迹
            </button>
          </div>
        </div>

        {traces.length === 0 ? (
          <div style={{ textAlign: "center", padding: 20, fontSize: 12, color: "var(--text-muted)" }}>
            暂无符合条件的执行轨迹记录。
          </div>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            {traces.slice(0, 12).map((tr) => (
              <div
                key={tr.trace_id}
                className="sql-block"
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  gap: 10,
                }}
              >
                <div style={{ minWidth: 0, flex: 1 }}>
                  <div style={{ fontWeight: 600, fontSize: 12.5 }}>{tr.question}</div>
                  <div className="mono" style={{ fontSize: 11, color: "var(--text-muted)", marginTop: 3 }}>
                    {tr.trace_id} · {tr.model} · {tr.status} · {tr.duration_ms}ms
                  </div>
                </div>
                <button className="icon-btn" onClick={() => handlePromoteTrace(tr.trace_id)}>
                  <ArrowRightCircle size={12} /> 送入校准队列
                </button>
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
