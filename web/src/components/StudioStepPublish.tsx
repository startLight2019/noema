import type { RefObject } from "react";
import { AlertTriangle, CheckCircle2, Rocket, ShieldAlert } from "lucide-react";
import type { ModelingDraftResult } from "../types";

interface Props {
  stepRef: RefObject<HTMLElement | null>;
  draft: ModelingDraftResult;
  busy: string | null;
  showDiff: boolean;
  liveYaml: string | null;
  yamlText: string;
  glossaryMd: string;
  forcePublish: boolean;
  publishedDomain: string | null;
  onToggleDiff: () => void;
  onPublish: () => void;
  onGoPolicies?: () => void;
  onGoAsk?: () => void;
  onForcePublishChange: (checked: boolean) => void;
  onYamlChange: (val: string) => void;
  onGlossaryChange: (val: string) => void;
}

export function StudioStepPublish({
  stepRef,
  draft,
  busy,
  showDiff,
  liveYaml,
  yamlText,
  glossaryMd,
  forcePublish,
  publishedDomain,
  onToggleDiff,
  onPublish,
  onGoPolicies,
  onGoAsk,
  onForcePublishChange,
  onYamlChange,
  onGlossaryChange,
}: Props) {
  return (
    <section ref={stepRef} className="turn-card studio-step-anchor" style={{ marginBottom: 0 }}>
      <div className="turn-header">
        <div>
          <h2 className="turn-question">3. 净化审计、门禁校验与一键热发布</h2>
          <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 4 }}>
            发布前可手工微调下方 YAML 与标准化业务词典；<code className="mono">sqlglot</code> 将拦截不存在的物理列。
          </div>
        </div>
        <div style={{ display: "flex", gap: 8 }}>
          <button className="icon-btn" onClick={onToggleDiff}>
            {showDiff ? "隐藏变更对比" : "与当前线上 YAML 对比"}
          </button>
          <button
            className="send-btn"
            onClick={onPublish}
            disabled={busy !== null || (!draft.audit.passed && !forcePublish)}
          >
            <Rocket size={13} style={{ marginRight: 5, verticalAlign: "-2px" }} />
            {busy === "publish" ? "发布中…" : "校验并热发布"}
          </button>
        </div>
      </div>

      {publishedDomain && (
        <div
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 12,
            flexWrap: "wrap",
            padding: "10px 14px",
            marginBottom: 12,
            borderRadius: 10,
            border: "1px solid var(--governed)",
            background: "var(--governed-soft)",
            color: "var(--governed)",
            fontSize: 13,
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <CheckCircle2 size={16} />
            <span>
              语义域「<strong className="mono">{publishedDomain}</strong>」与业务词典已热发布生效，问数台与默认权限同步就绪。
            </span>
          </div>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            {onGoPolicies && (
              <button type="button" className="icon-btn" onClick={onGoPolicies}>
                去权限中心配置角色
              </button>
            )}
            {onGoAsk && (
              <button
                type="button"
                className="send-btn"
                style={{ padding: "6px 12px", fontSize: 12 }}
                onClick={onGoAsk}
              >
                立即去问数台向新表提问 →
              </button>
            )}
          </div>
        </div>
      )}

      {showDiff && liveYaml !== null && (
        <pre className="sql-block mono" style={{ maxHeight: 220, overflowY: "auto", marginBottom: 12, fontSize: 12 }}>
          {(() => {
            const oldLines = new Set(liveYaml.split("\n"));
            const newLines = new Set(yamlText.split("\n"));
            const removed = liveYaml
              .split("\n")
              .filter((l) => l.trim() && !newLines.has(l))
              .slice(0, 30)
              .map((l) => `- ${l}`);
            const added = yamlText
              .split("\n")
              .filter((l) => l.trim() && !oldLines.has(l))
              .slice(0, 40)
              .map((l) => `+ ${l}`);
            return [...removed, ...added].join("\n") || "（与当前生效 YAML 一致，无变更）";
          })()}
        </pre>
      )}

      {(draft.sanitized.blocked_patterns.length > 0 || draft.sanitized.warnings.length > 0) && (
        <div className="status-banner err" style={{ marginBottom: 10 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 6, fontWeight: 600 }}>
            <ShieldAlert size={14} color="var(--accent)" /> 文档安全净化报告
          </div>
          {draft.sanitized.warnings.map((w, i) => (
            <div key={i} style={{ fontSize: 12, marginTop: 4 }}>{w}</div>
          ))}
          {draft.sanitized.blocked_patterns.map((b, i) => (
            <div key={i} className="mono" style={{ fontSize: 12, color: "var(--accent)", marginTop: 3 }}>
              已拦截：{b}
            </div>
          ))}
        </div>
      )}

      <div className={`status-banner ${draft.audit.passed ? "ok" : "err"}`}>
        <div style={{ display: "flex", alignItems: "center", gap: 6, fontWeight: 600 }}>
          {draft.audit.passed ? (
            <CheckCircle2 size={14} color="var(--governed)" />
          ) : (
            <AlertTriangle size={14} color="var(--accent)" />
          )}
          <span>{draft.audit.passed ? "物理表与 SQL 公式门禁校验通过" : "发现校验告警或错误，请核对修正后发布"}</span>
        </div>
        {draft.audit.issues.map((iss, idx) => (
          <div key={idx} style={{ fontSize: 12, marginTop: 4 }}>
            [{iss.severity}] <span className="mono">{iss.target}</span>：{iss.message}
          </div>
        ))}
        {!draft.audit.passed && (
          <label
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: 6,
              marginTop: 8,
              fontSize: 12.5,
              fontWeight: 600,
              cursor: "pointer",
            }}
          >
            <input
              type="checkbox"
              checked={forcePublish}
              onChange={(e) => onForcePublishChange(e.target.checked)}
            />
            我已知晓门禁告警，仍强制发布
          </label>
        )}
      </div>

      <div className="studio-dual-grid">
        <div>
          <strong style={{ fontSize: 12 }}>语义模型草案 (domain.yaml)</strong>
          <textarea
            className="yaml-editor"
            style={{ minHeight: 280, marginTop: 6 }}
            value={yamlText}
            onChange={(e) => onYamlChange(e.target.value)}
            spellCheck={false}
          />
        </div>
        <div>
          <strong style={{ fontSize: 12 }}>标准化口径文档 (business_glossary.md)</strong>
          <textarea
            className="yaml-editor"
            style={{ minHeight: 280, marginTop: 6 }}
            value={glossaryMd}
            onChange={(e) => onGlossaryChange(e.target.value)}
            spellCheck={false}
          />
        </div>
      </div>
    </section>
  );
}
