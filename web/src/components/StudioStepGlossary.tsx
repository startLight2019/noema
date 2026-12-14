import type { RefObject } from "react";
import { FileUp, Sparkles } from "lucide-react";
import { notifyToast } from "./ToastHost";

interface Props {
  stepRef: RefObject<HTMLElement | null>;
  busy: string | null;
  docNote: string | null;
  domainName: string;
  domainNameEdited: boolean;
  selectedTables: string[];
  rawDocText: string;
  onDomainNameChange: (val: string) => void;
  onResetDomainNameAuto: () => void;
  onRawDocChange: (val: string) => void;
  onLoadSampleGlossary: () => void;
  onFileUpload: (file: File | undefined) => Promise<void>;
  onGenerateDraft: () => void;
}

export function StudioStepGlossary({
  stepRef,
  busy,
  docNote,
  domainName,
  domainNameEdited,
  selectedTables,
  rawDocText,
  onDomainNameChange,
  onResetDomainNameAuto,
  onRawDocChange,
  onLoadSampleGlossary,
  onFileUpload,
  onGenerateDraft,
}: Props) {
  return (
    <section ref={stepRef} className="turn-card studio-step-anchor" style={{ marginBottom: 0 }}>
      <div className="turn-header">
        <div>
          <h2 className="turn-question">2. 上传非规范业务说明 → 安全净化与 AI 自动建模</h2>
          <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 4 }}>
            支持上传零散 Markdown/文本口径说明，系统会自动剥离 HTML/脚本、拦截提示词注入后再结合真实表字段生成标准化草案。
          </div>
        </div>
        <div style={{ display: "flex", gap: 6, flexShrink: 0, whiteSpace: "nowrap" }}>
          <button
            className="icon-btn"
            type="button"
            onClick={onLoadSampleGlossary}
            disabled={busy !== null}
            title="填入包含业务口径与恶意注入测试语句的示例文本"
          >
            填入体验素材
          </button>
          <label className="icon-btn" style={{ cursor: "pointer" }}>
            <FileUp size={13} /> 上传 .docx/.md
            <input
              type="file"
              accept=".md,.markdown,.txt,.docx"
              style={{ display: "none" }}
              onChange={(e) =>
                onFileUpload(e.target.files?.[0]).catch((err) =>
                  notifyToast({ ok: false, text: err instanceof Error ? err.message : "读取文档失败" }),
                )
              }
            />
          </label>
          <button className="send-btn" style={{ whiteSpace: "nowrap" }} onClick={onGenerateDraft} disabled={busy !== null}>
            <Sparkles size={13} style={{ marginRight: 5, verticalAlign: "-2px" }} />
            {busy === "draft" ? "净化建模中…" : "净化并生成草案"}
          </button>
        </div>
      </div>

      {docNote && (
        <div
          style={{
            padding: "6px 10px",
            marginBottom: 10,
            borderRadius: 8,
            background: "var(--governed-soft)",
            color: "var(--governed)",
            fontSize: 12,
          }}
        >
          {docNote}
        </div>
      )}

      <div style={{ display: "flex", gap: 8, marginBottom: 10, alignItems: "center", flexWrap: "wrap" }}>
        <span style={{ fontSize: 12, color: "var(--text-muted)" }}>业务域标识：</span>
        <input
          id="studio-domain-name"
          name="domain_name"
          value={domainName}
          placeholder="留空则由 AI 自动命名"
          onChange={(e) => onDomainNameChange(e.target.value)}
          className="mono"
          style={{
            width: 210,
            padding: "5px 8px",
            borderRadius: 6,
            border: "1px solid var(--border)",
            background: "var(--bg)",
            color: "var(--text)",
            fontSize: 12,
          }}
        />
        {domainNameEdited && (
          <button type="button" className="icon-btn" onClick={onResetDomainNameAuto}>
            恢复自动命名
          </button>
        )}
        <span style={{ fontSize: 12, color: "var(--text-muted)" }}>
          已选表：{selectedTables.join(", ") || "无"}
        </span>
      </div>

      <textarea
        id="studio-raw-doc"
        name="raw_doc_text"
        value={rawDocText}
        onChange={(e) => onRawDocChange(e.target.value)}
        placeholder="粘贴或上传业务指标定义、同义词、过滤规则说明（系统自动隔离危险指令并归一化格式）…"
        style={{
          width: "100%",
          minHeight: 185,
          padding: 12,
          borderRadius: 8,
          border: "1px solid var(--border)",
          background: "var(--bg)",
          color: "var(--text)",
          fontSize: 12,
          lineHeight: 1.55,
        }}
      />
    </section>
  );
}
