import { useState } from "react";
import { Check, Copy, ThumbsDown, X } from "lucide-react";
import { submitFeedback } from "../api";
import type { TurnItem } from "../types";

interface Props {
  turn: TurnItem | null;
  sessionId: string;
  onClose: () => void;
  onFeedbackSaved: () => void;
}

export function EvidenceDrawer({ turn, sessionId, onClose, onFeedbackSaved }: Props) {
  const [copied, setCopied] = useState(false);
  const [note, setNote] = useState("");
  const [submitted, setSubmitted] = useState(false);

  if (!turn || !turn.compiled) return null;

  const copySql = async () => {
    await navigator.clipboard.writeText(turn.compiled?.sql || "");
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

  return (
    <div className="drawer-backdrop" onClick={onClose}>
      <aside className="drawer-panel" onClick={(e) => e.stopPropagation()}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <h3 style={{ margin: 0, fontFamily: "var(--font-display)" }}>审计与证据抽屉</h3>
          <button className="icon-btn" onClick={onClose}>
            <X size={14} /> 关闭
          </button>
        </div>

        <p style={{ fontSize: 13, color: "var(--text-muted)", marginTop: 10 }}>
          问题：{turn.question}
        </p>

        <div style={{ marginTop: 16 }}>
          <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 6 }}>
            <strong style={{ fontSize: 13 }}>编译 SQL（{turn.compiled.dialect}）</strong>
            <button className="icon-btn" onClick={copySql}>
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
      </aside>
    </div>
  );
}
