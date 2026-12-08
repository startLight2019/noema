import { useEffect, useState } from "react";
import { AlertTriangle, Check, Copy, ThumbsDown, X } from "lucide-react";
import { submitFeedback } from "../api";
import type { TurnItem } from "../types";

interface Props {
  turn: TurnItem | null;
  sessionId: string;
  variant?: "overlay" | "docked";
  onClose: () => void;
  onFeedbackSaved: () => void;
}

export function EvidenceDrawer({
  turn,
  sessionId,
  variant = "overlay",
  onClose,
  onFeedbackSaved,
}: Props) {
  const [copied, setCopied] = useState(false);
  const [note, setNote] = useState("");
  const [submitted, setSubmitted] = useState(false);

  useEffect(() => {
    setSubmitted(false);
    setNote("");
    setCopied(false);
  }, [turn?.id]);

  if (!turn || (!turn.compiled && !turn.error_detail)) return null;

  const isDocked = variant === "docked";

  const copyPayload = async (text: string) => {
    await navigator.clipboard.writeText(text);
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  };

  const handleReport = async () => {
    await submitFeedback({
      session_id: sessionId,
      question: turn.question,
      sql: turn.compiled?.sql || "",
      contract: turn.contract,
      note: note || "用户标记口径或结果待校准",
    });
    setSubmitted(true);
    setNote("");
    onFeedbackSaved();
  };

  const err = turn.error_detail;

  const panelContent = (
    <>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
        <h3 style={{ margin: 0, fontFamily: "var(--font-display)" }}>
          {err ? "异常诊断与排查" : "审计与证据面板"}
        </h3>
        <button type="button" className="icon-btn" onClick={onClose} aria-label="关闭证据面板">
          <X size={14} /> 关闭
        </button>
      </div>

      <p style={{ fontSize: 13, color: "var(--text-muted)", marginTop: 10 }}>
        问题：{turn.question}
      </p>

      {err && (
        <div style={{ display: "flex", flexDirection: "column", gap: 14, marginTop: 14 }}>
          <div className="status-banner err" style={{ marginBottom: 0 }}>
            <div style={{ display: "flex", alignItems: "center", gap: 6, fontWeight: 700 }}>
              <AlertTriangle size={14} color="var(--accent)" />
              <span>{err.summary}</span>
            </div>
            <div style={{ fontSize: 12.5, color: "var(--text)", marginTop: 8, lineHeight: 1.55 }}>
              排查建议：{err.hint}
            </div>
          </div>

          <div>
            <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 6 }}>
              <strong style={{ fontSize: 13 }}>运行时上下文</strong>
              <button
                className="icon-btn"
                onClick={() => copyPayload(JSON.stringify(err, null, 2))}
              >
                {copied ? <Check size={13} /> : <Copy size={13} />}
                {copied ? "已复制" : "复制诊断 JSON"}
              </button>
            </div>
            <div className="sql-block mono" style={{ lineHeight: 1.7 }}>
              <div>Trace ID：{err.trace_id}</div>
              <div>异常类别：{err.category}</div>
              <div>失败阶段：{err.stage}</div>
              <div>活跃模型：{err.model}</div>
              <div>目标方言：{err.dialect}</div>
              <div>尝试轮次：{err.attempts}</div>
              <div>发生时间：{err.timestamp}</div>
            </div>
          </div>

          <div>
            <strong style={{ fontSize: 13 }}>原始异常堆栈摘要</strong>
            <pre className="sql-block mono" style={{ marginTop: 6 }}>
              {err.raw_error}
            </pre>
          </div>

          {err.attempt_errors.length > 0 && (
            <div>
              <strong style={{ fontSize: 13 }}>重试历史记录</strong>
              <pre className="sql-block mono" style={{ marginTop: 6 }}>
                {err.attempt_errors.join("\n")}
              </pre>
            </div>
          )}
        </div>
      )}

      {turn.compiled && (
        <>
          <div style={{ marginTop: 16 }}>
            <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 6 }}>
              <strong style={{ fontSize: 13 }}>编译 SQL（{turn.compiled.dialect}）</strong>
              <button className="icon-btn" onClick={() => copyPayload(turn.compiled?.sql || "")}>
                {copied ? <Check size={13} /> : <Copy size={13} />}
                {copied ? "已复制" : "复制 SQL"}
              </button>
            </div>
            <pre className="sql-block mono">{turn.compiled.sql}</pre>
          </div>

          <div style={{ marginTop: 16 }}>
            <strong style={{ fontSize: 13 }}>行级权限与表范围</strong>
            <div className="sql-block mono" style={{ marginTop: 6 }}>
              <div>基表：{turn.compiled.tables.join(", ")}</div>
              <div>
                行权限：
                {turn.compiled.applied_row_policies.length > 0
                  ? turn.compiled.applied_row_policies.join(" AND ")
                  : "（当前管理员全量视野）"}
              </div>
            </div>
          </div>

          <div style={{ marginTop: 16 }}>
            <strong style={{ fontSize: 13 }}>不可变快照指纹（SHA-256）</strong>
            <div className="sql-block mono" style={{ marginTop: 6 }}>
              {turn.snapshot_hash}
            </div>
          </div>

          {turn.doc_citations.length > 0 && (
            <div style={{ marginTop: 16 }}>
              <strong style={{ fontSize: 13 }}>业务口径与制度依据引用</strong>
              <div style={{ display: "flex", flexDirection: "column", gap: 8, marginTop: 6 }}>
                {turn.doc_citations.map((doc, idx) => (
                  <div key={idx} className="sql-block" style={{ fontSize: 12 }}>
                    <div style={{ fontWeight: 600, marginBottom: 4 }}>
                      {doc.source} · {doc.heading}
                    </div>
                    <div style={{ color: "var(--text-muted)", lineHeight: 1.5 }}>{doc.content}</div>
                  </div>
                ))}
              </div>
            </div>
          )}

          <div style={{ marginTop: 22, paddingTop: 16, borderTop: "1px solid var(--border)" }}>
            <strong style={{ fontSize: 13 }}>口径有误？送入校准队列</strong>
            <div style={{ display: "flex", gap: 8, marginTop: 8 }}>
              <input
                value={note}
                onChange={(e) => setNote(e.target.value)}
                placeholder="输入期望口径或纠偏备注…"
                style={{
                  flex: 1,
                  padding: "8px 10px",
                  borderRadius: 8,
                  border: "1px solid var(--border)",
                  background: "var(--bg)",
                  color: "var(--text)",
                  fontSize: 13,
                }}
              />
              <button className="icon-btn" onClick={handleReport} disabled={submitted}>
                <ThumbsDown size={13} />
                {submitted ? "已入队" : "提交校准"}
              </button>
            </div>
          </div>
        </>
      )}
    </>
  );

  if (isDocked) {
    return (
      <aside
        className="workbench-inspector"
        aria-label={err ? "异常诊断与排查面板" : "审计与证据面板"}
      >
        {panelContent}
      </aside>
    );
  }

  return (
    <div className="drawer-backdrop" onClick={onClose}>
      <aside
        className="drawer-panel"
        role="dialog"
        aria-modal="true"
        aria-label={err ? "异常诊断与排查抽屉" : "审计与证据抽屉"}
        onClick={(e) => e.stopPropagation()}
      >
        {panelContent}
      </aside>
    </div>
  );
}
