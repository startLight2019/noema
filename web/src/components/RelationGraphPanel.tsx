import { useEffect, useRef, useState } from "react";
import { CheckSquare, GitMerge, Sparkles } from "lucide-react";
import { analyzeStudioRelations, type DiscoveredRelationItem, type RelationAnalyzeResult } from "../api";

interface Props {
  selectedTables: string[];
  datasourceUrl: string;
  confirmedRelations: DiscoveredRelationItem[];
  onConfirmedChange: (next: DiscoveredRelationItem[]) => void;
  onSelectTables: (tableNames: string[]) => void;
  onBusyChange?: (busy: boolean) => void;
}

const EVIDENCE_LABEL: Record<DiscoveredRelationItem["evidence_type"], string> = {
  physical_fk: "物理外键",
  llm_semantic: "AI 语义推理",
  shared_key: "同名业务键",
  naming_convention: "规范映射",
};

function relKey(r: DiscoveredRelationItem): string {
  return `${r.source_table}.${r.source_column}->${r.target_table}.${r.target_column}`;
}

export function RelationGraphPanel({
  selectedTables,
  datasourceUrl,
  confirmedRelations,
  onConfirmedChange,
  onSelectTables,
  onBusyChange,
}: Props) {
  const [result, setResult] = useState<RelationAnalyzeResult | null>(null);
  const [lastScope, setLastScope] = useState<"all" | "selected">("all");
  const [busy, setBusy] = useState<"all" | "selected" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const reqSeqRef = useRef(0);

  useEffect(() => {
    onBusyChange?.(busy !== null);
  }, [busy, onBusyChange]);

  const runAnalyze = async (tables: string[], mode: "all" | "selected") => {
    const reqId = ++reqSeqRef.current;
    setBusy(mode);
    setLastScope(mode);
    setError(null);
    setResult(null);
    onConfirmedChange([]);
    try {
      const res = await analyzeStudioRelations({
        tables,
        datasource_url: datasourceUrl,
        verify_overlap: true,
      });
      if (reqId !== reqSeqRef.current) return;
      setResult(res);
      onConfirmedChange(res.relations.filter((r) => r.confidence >= 0.75));
    } catch (err) {
      if (reqId !== reqSeqRef.current) return;
      setError(err instanceof Error ? err.message : "表关联探测失败");
    } finally {
      if (reqId === reqSeqRef.current) {
        setBusy(null);
      }
    }
  };

  const selectedKeys = new Set(confirmedRelations.map(relKey));

  const toggleRelation = (rel: DiscoveredRelationItem) => {
    const key = relKey(rel);
    if (selectedKeys.has(key)) {
      onConfirmedChange(confirmedRelations.filter((r) => relKey(r) !== key));
    } else {
      onConfirmedChange([...confirmedRelations, rel]);
    }
  };

  const handleIncludeTables = () => {
    const src = confirmedRelations.length > 0 ? confirmedRelations : result?.relations || [];
    const names = Array.from(new Set(src.flatMap((r) => [r.source_table, r.target_table])));
    if (names.length > 0) {
      onSelectTables(names);
    }
  };

  return (
    <section className="turn-card" style={{ marginBottom: 0 }}>
      <div className="turn-header">
        <div>
          <div className="turn-question">
            <GitMerge size={14} style={{ verticalAlign: "-2px", marginRight: 6 }} />
            AI 全库表关联自动探测（免外键约束）
          </div>
          <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 4 }}>
            即使库里没建物理外键、关联耦合在业务字段中，AI 也可全库扫描字段语义 + 抽样交叉实证，自动推荐 JOIN 关系并在生成草案时自动带入。
          </div>
        </div>
        <div style={{ display: "flex", gap: 6, flexShrink: 0, whiteSpace: "nowrap" }}>
          <button
            type="button"
            className="send-btn"
            style={{ padding: "6px 12px", fontSize: 12 }}
            onClick={() => runAnalyze([], "all")}
            disabled={busy !== null}
          >
            <Sparkles size={12} style={{ marginRight: 5, verticalAlign: "-1px" }} />
            {busy === "all" ? "全库推理中…" : "AI 分析全库表关联"}
          </button>
          <button
            type="button"
            className="icon-btn"
            onClick={() => runAnalyze(selectedTables, "selected")}
            disabled={selectedTables.length < 2 || busy !== null}
            title="仅分析上方已勾选的至少 2 张表"
          >
            {busy === "selected" ? "分析中…" : "仅分析已勾选表"}
          </button>
        </div>
      </div>

      {busy && (
        <div
          style={{
            padding: "8px 10px",
            borderRadius: 8,
            background: "var(--governed-soft)",
            color: "var(--governed)",
            fontSize: 12,
            marginBottom: 8,
          }}
        >
          {busy === "all"
            ? "正在扫描全库表结构并交由 AI 推理隐式表关联（视表数量与模型响应而定），请稍候…"
            : "正在分析已选表的关联字段并验证样本命中率，请稍候…"}
        </div>
      )}

      {error && (
        <div
          style={{
            padding: "8px 10px",
            borderRadius: 8,
            background: "var(--accent-soft)",
            color: "var(--accent)",
            fontSize: 12,
            marginBottom: 8,
          }}
        >
          {error}
        </div>
      )}

      {result && (
        <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              gap: 10,
              flexWrap: "wrap",
              padding: "8px 12px",
              borderRadius: 8,
              background: "var(--bg)",
              border: "1px solid var(--border)",
              fontSize: 12,
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
              <span
                className="badge exploratory"
                style={{ cursor: "default", padding: "2px 8px", fontSize: 11 }}
              >
                {lastScope === "all" ? "全库分析" : "已勾选表分析"}
              </span>
              <span
                className={`badge ${result.used_llm ? "governed" : "exploratory"}`}
                style={{ cursor: "default", padding: "2px 8px", fontSize: 11 }}
              >
                {result.used_llm ? "AI 深度语义推理" : "规则启发式分析"}
              </span>
              <span style={{ color: "var(--text-muted)" }}>
                已探测 {result.analyzed_table_count} 张表
                {result.duration_ms ? ` · 耗时 ${(result.duration_ms / 1000).toFixed(1)}s` : ""}
              </span>
              <span>{result.summary}</span>
            </div>
            {result.relations.length > 0 && (
              <div style={{ display: "flex", gap: 6, flexShrink: 0 }}>
                <button
                  type="button"
                  className="icon-btn"
                  style={{ padding: "3px 8px", fontSize: 11 }}
                  onClick={handleIncludeTables}
                >
                  <CheckSquare size={12} /> 一键勾选涉及的关联表
                </button>
                <button
                  type="button"
                  className="icon-btn"
                  style={{ padding: "3px 8px", fontSize: 11 }}
                  onClick={() => onConfirmedChange(result.relations)}
                >
                  全选
                </button>
                <button
                  type="button"
                  className="icon-btn"
                  style={{ padding: "3px 8px", fontSize: 11 }}
                  onClick={() => onConfirmedChange([])}
                >
                  清空
                </button>
              </div>
            )}
          </div>

          {result.relations.length === 0 ? (
            <div style={{ fontSize: 12, color: "var(--text-muted)", padding: "6px 2px" }}>
              未发现跨表关联候选（若当前库仅 1 张表可跳过此步，直接进入下方语义建模）。
            </div>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 6, maxHeight: 260, overflowY: "auto" }}>
              {result.relations.map((rel) => {
                const key = relKey(rel);
                const checked = selectedKeys.has(key);
                return (
                  <label
                    key={key}
                    style={{
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "space-between",
                      gap: 10,
                      padding: "8px 10px",
                      borderRadius: 8,
                      border: `1px solid ${checked ? "var(--governed)" : "var(--border)"}`,
                      background: checked ? "var(--governed-soft)" : "var(--bg)",
                      cursor: "pointer",
                      fontSize: 12,
                      flexWrap: "wrap",
                    }}
                  >
                    <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                      <input
                        id={`rel-chk-${key}`}
                        name="confirmed_relation"
                        type="checkbox"
                        checked={checked}
                        onChange={() => toggleRelation(rel)}
                      />
                      <span className="mono" style={{ fontWeight: 600 }}>
                        {rel.source_table}.{rel.source_column}
                      </span>
                      <span style={{ color: "var(--text-muted)", fontSize: 11 }}>
                        ──({rel.join_type} JOIN)──▶
                      </span>
                      <span className="mono" style={{ fontWeight: 600 }}>
                        {rel.target_table}.{rel.target_column}
                      </span>
                    </div>
                    <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                      <span className="badge governed" style={{ cursor: "default", padding: "1px 6px", fontSize: 11 }}>
                        {Math.round(rel.confidence * 100)}%
                      </span>
                      <span className="badge exploratory" style={{ cursor: "default", padding: "1px 6px", fontSize: 11 }}>
                        {EVIDENCE_LABEL[rel.evidence_type]}
                      </span>
                      {rel.overlap_ratio !== null && rel.overlap_ratio !== undefined && (
                        <span className="mono" style={{ fontSize: 11, color: "var(--governed)" }}>
                          样本命中 {Math.round(rel.overlap_ratio * 100)}%
                        </span>
                      )}
                      {rel.reason && (
                        <span style={{ color: "var(--text-muted)", fontSize: 11.5 }}>{rel.reason}</span>
                      )}
                    </div>
                  </label>
                );
              })}
            </div>
          )}

          {result.relations.length > 0 && (
            <div style={{ fontSize: 11.5, color: "var(--text-muted)" }}>
              已确认 <strong>{confirmedRelations.length}</strong> / {result.relations.length} 条关联：下方点击「净化并生成草案」时将自动写入 <code className="mono">relations</code> 并支持跨表提问。
            </div>
          )}
        </div>
      )}
    </section>
  );
}
