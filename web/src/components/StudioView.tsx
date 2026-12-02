import { useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, Database, FileUp, Rocket, ShieldAlert, Sparkles, Trash2 } from "lucide-react";
import {
  activateStudioDatasource,
  deleteStudioDatasource,
  extractDocText,
  fetchActiveGlossary,
  fetchSemanticYaml,
  fetchStudioDatasources,
  generateModelingDraft,
  inspectStudioDatasource,
  publishModelingDraft,
} from "../api";
import type { DatasourceProfileItem, ModelingDraftResult, StudioTableMeta } from "../types";

interface Props {
  onPublished: () => void;
}

export function StudioView({ onPublished }: Props) {
  const [dsName, setDsName] = useState("");
  const [dsUrl, setDsUrl] = useState("");
  const [profiles, setProfiles] = useState<DatasourceProfileItem[]>([]);
  const [activeLabel, setActiveLabel] = useState("");
  const [dialect, setDialect] = useState("");
  const [tables, setTables] = useState<StudioTableMeta[]>([]);
  const [selectedTables, setSelectedTables] = useState<string[]>([]);
  const [previewTable, setPreviewTable] = useState<StudioTableMeta | null>(null);
  const [domainName, setDomainName] = useState("custom_domain");
  const [rawDocText, setRawDocText] = useState("");
  const [docFilename, setDocFilename] = useState("business_notes.md");
  const [draft, setDraft] = useState<ModelingDraftResult | null>(null);
  const [yamlText, setYamlText] = useState("");
  const [liveYaml, setLiveYaml] = useState<string | null>(null);
  const [showDiff, setShowDiff] = useState(false);
  const [glossaryMd, setGlossaryMd] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [notice, setNotice] = useState<{ ok: boolean; text: string } | null>(null);

  const probe = async (urlOverride?: string) => {
    setBusy("probe");
    setNotice(null);
    try {
      const res = await inspectStudioDatasource({ url: urlOverride ?? dsUrl });
      setActiveLabel(res.datasource);
      setDialect(res.dialect);
      setTables(res.tables);
      if (res.tables.length > 0) {
        const defaultTbl =
          res.tables.find((t) => t.name === "ads_sale_detail") ||
          res.tables.find((t) => t.name === "dws_sales_order") ||
          res.tables[0];
        setSelectedTables((prev) => (prev.length > 0 ? prev : [defaultTbl.name]));
        setPreviewTable(defaultTbl);
      }
    } catch (err) {
      setNotice({ ok: false, text: err instanceof Error ? err.message : "探测失败" });
    } finally {
      setBusy(null);
    }
  };

  const loadProfiles = () => {
    fetchStudioDatasources().then(setProfiles).catch(() => {});
  };

  useEffect(() => {
    probe("").catch(() => {});
    loadProfiles();
    fetchActiveGlossary()
      .then((g) => {
        if (g.domain) setDomainName(g.domain);
        if (g.glossary_md) setRawDocText(g.glossary_md);
      })
      .catch(() => {});
  }, []);

  const handleActivate = async () => {
    if (!dsUrl.trim()) return;
    setBusy("activate");
    setNotice(null);
    try {
      const res = await activateStudioDatasource({ url: dsUrl, name: dsName });
      setNotice({
        ok: true,
        text: `已加密保存并热切换数据源至 ${res.datasource}（共 ${res.table_count} 张表）。`,
      });
      setDsUrl("");
      setDsName("");
      loadProfiles();
      await probe("");
      onPublished();
    } catch (err) {
      setNotice({ ok: false, text: err instanceof Error ? err.message : "切换失败" });
    } finally {
      setBusy(null);
    }
  };

  const handleActivateSaved = async (profileId: string) => {
    setBusy("activate");
    setNotice(null);
    try {
      const res = await activateStudioDatasource({ profile_id: profileId });
      setNotice({
        ok: true,
        text: `已切换到数据源 ${res.datasource}（共 ${res.table_count} 张表）。`,
      });
      loadProfiles();
      await probe("");
      onPublished();
    } catch (err) {
      setNotice({ ok: false, text: err instanceof Error ? err.message : "切换失败" });
    } finally {
      setBusy(null);
    }
  };

  const handleDeleteSaved = async (profileId: string) => {
    try {
      await deleteStudioDatasource(profileId);
      loadProfiles();
    } catch (err) {
      setNotice({ ok: false, text: err instanceof Error ? err.message : "删除失败" });
    }
  };

  const handleFileUpload = async (file: File | undefined) => {
    if (!file) return;
    setDocFilename(file.name);
    if (file.name.toLowerCase().endsWith(".docx")) {
      const buf = new Uint8Array(await file.arrayBuffer());
      let bin = "";
      buf.forEach((b) => {
        bin += String.fromCharCode(b);
      });
      const res = await extractDocText({ filename: file.name, content_base64: btoa(bin) });
      setRawDocText(res.text);
      setNotice({
        ok: true,
        text: `已从 Word 文档 ${file.name} 提取并净化 ${res.text.length} 字符（拦截 ${res.blocked_patterns.length} 条可疑指令）。`,
      });
      return;
    }
    const text = await file.text();
    setRawDocText(text);
    setNotice({ ok: true, text: `已载入文档 ${file.name}（${text.length} 字符），生成草案时将自动净化校验。` });
  };

  const handleToggleDiff = async () => {
    if (!showDiff && liveYaml === null) {
      const cur = await fetchSemanticYaml().catch(() => null);
      setLiveYaml(cur?.yaml_text ?? "");
    }
    setShowDiff((v) => !v);
  };

  const handleGenerateDraft = async () => {
    if (selectedTables.length === 0) {
      setNotice({ ok: false, text: "请至少勾选 1 张物理表后再生成语义草案。" });
      return;
    }
    setBusy("draft");
    setNotice(null);
    try {
      const res = await generateModelingDraft({
        tables: selectedTables,
        domain_name: domainName.trim() || "custom_domain",
        datasource_name: activeLabel.split("/").pop() || "custom_db",
        raw_doc_text: rawDocText,
        doc_filename: docFilename,
        datasource_url: dsUrl,
      });
      setDraft(res);
      setYamlText(res.yaml_text);
      setGlossaryMd(res.glossary_md);
      setNotice({
        ok: res.audit.passed,
        text: res.used_llm
          ? "已结合物理 Schema 与净化后业务说明生成 AI 语义及口径草案。"
          : "已基于物理表结构生成确定性语义草案（未接入模型或回退基线）。",
      });
    } catch (err) {
      setNotice({ ok: false, text: err instanceof Error ? err.message : "生成失败" });
    } finally {
      setBusy(null);
    }
  };

  const handlePublish = async () => {
    setBusy("publish");
    setNotice(null);
    try {
      const res = await publishModelingDraft({ yaml_text: yamlText, glossary_md: glossaryMd });
      setNotice({
        ok: true,
        text: `已通过门禁校验并热发布语义域「${res.domain}」与业务词典，问数台与权限默认角色已同步刷新！`,
      });
      onPublished();
    } catch (err) {
      setNotice({ ok: false, text: err instanceof Error ? err.message : "发布失败" });
    } finally {
      setBusy(null);
    }
  };

  const toggleTable = (name: string) => {
    setSelectedTables((prev) =>
      prev.includes(name) ? prev.filter((t) => t !== name) : [...prev, name],
    );
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      {notice && (
        <div
          className="turn-card"
          style={{
            marginBottom: 0,
            padding: "10px 14px",
            borderColor: notice.ok ? "var(--governed)" : "var(--accent)",
            background: notice.ok ? "var(--governed-soft)" : "var(--accent-soft)",
            color: notice.ok ? "var(--governed)" : "var(--accent)",
            fontSize: 13,
          }}
        >
          {notice.text}
        </div>
      )}

      <section className="turn-card" style={{ marginBottom: 0 }}>
        <div className="turn-header">
          <div>
            <div className="turn-question">1. 数据源自定义接入与物理选表</div>
            <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 4 }}>
              当前活跃：<span className="mono">{activeLabel || "加载中…"}</span>（{dialect || "-"}）。支持输入 MySQL / PG 只读连接串探测表结构并热切换。
            </div>
          </div>
          <button className="icon-btn" onClick={() => probe()} disabled={busy !== null}>
            <Database size={13} /> {busy === "probe" ? "探测中…" : "探测表清单"}
          </button>
        </div>

        <div style={{ display: "flex", gap: 8, marginBottom: 12, flexWrap: "wrap" }}>
          <input
            value={dsName}
            onChange={(e) => setDsName(e.target.value)}
            placeholder="名称（可选，如 零售正式库）"
            style={{
              flex: "0 0 220px",
              padding: "8px 10px",
              borderRadius: 8,
              border: "1px solid var(--border)",
              background: "var(--bg)",
              color: "var(--text)",
              fontSize: 12,
            }}
          />
          <input
            value={dsUrl}
            onChange={(e) => setDsUrl(e.target.value)}
            placeholder="留空探测当前库，或输入只读连接串如 mysql+pymysql://user:pass@127.0.0.1:3306/db"
            className="mono"
            style={{
              flex: 1,
              minWidth: 260,
              padding: "8px 10px",
              borderRadius: 8,
              border: "1px solid var(--border)",
              background: "var(--bg)",
              color: "var(--text)",
              fontSize: 12,
            }}
          />
          <button className="icon-btn" onClick={handleActivate} disabled={!dsUrl.trim() || busy !== null}>
            保存并设为当前库
          </button>
        </div>

        {profiles.length > 0 && (
          <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginBottom: 14 }}>
            {profiles.map((p) => (
              <div
                key={p.id}
                style={{
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 6,
                  padding: "4px 8px",
                  borderRadius: 8,
                  border: `1px solid ${p.is_active ? "var(--governed)" : "var(--border)"}`,
                  background: p.is_active ? "var(--governed-soft)" : "var(--bg)",
                  fontSize: 12,
                }}
              >
                <button
                  type="button"
                  onClick={() => handleActivateSaved(p.id)}
                  disabled={busy !== null}
                  style={{
                    border: "none",
                    background: "transparent",
                    color: p.is_active ? "var(--governed)" : "var(--text)",
                    cursor: "pointer",
                    fontWeight: p.is_active ? 600 : 400,
                    padding: 0,
                    fontSize: 12,
                  }}
                >
                  {p.name} ({p.dialect})
                </button>
                <button
                  type="button"
                  title="删除数据源配置"
                  onClick={() => handleDeleteSaved(p.id)}
                  style={{
                    border: "none",
                    background: "transparent",
                    color: "var(--text-muted)",
                    cursor: "pointer",
                    padding: 2,
                    display: "inline-flex",
                  }}
                >
                  <Trash2 size={12} />
                </button>
              </div>
            ))}
          </div>
        )}

        <div style={{ display: "grid", gridTemplateColumns: "minmax(240px, 1fr) 1.5fr", gap: 12 }}>
          <div
            style={{
              maxHeight: 240,
              overflowY: "auto",
              border: "1px solid var(--border)",
              borderRadius: 10,
              padding: 8,
            }}
          >
            {tables.map((t) => {
              const checked = selectedTables.includes(t.name);
              return (
                <div
                  key={t.name}
                  onClick={() => setPreviewTable(t)}
                  style={{
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                    gap: 8,
                    padding: "6px 8px",
                    borderRadius: 6,
                    cursor: "pointer",
                    background: previewTable?.name === t.name ? "var(--surface-subtle)" : undefined,
                    fontSize: 12,
                  }}
                >
                  <label style={{ display: "flex", alignItems: "center", gap: 6, cursor: "pointer" }}>
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={() => toggleTable(t.name)}
                      onClick={(e) => e.stopPropagation()}
                    />
                    <span className="mono">{t.name}</span>
                  </label>
                  <span style={{ color: "var(--text-muted)", fontSize: 11 }}>{t.column_count} 列</span>
                </div>
              );
            })}
          </div>

          <div
            style={{
              maxHeight: 240,
              overflowY: "auto",
              border: "1px solid var(--border)",
              borderRadius: 10,
              padding: 10,
              background: "var(--bg)",
            }}
          >
            {previewTable ? (
              <>
                <div style={{ fontSize: 12, fontWeight: 600, marginBottom: 6 }}>
                  表结构预览：<span className="mono">{previewTable.name}</span>{" "}
                  <span style={{ color: "var(--text-muted)", fontWeight: 400 }}>{previewTable.comment}</span>
                </div>
                <table className="data-table" style={{ fontSize: 11 }}>
                  <thead>
                    <tr>
                      <th>列名</th>
                      <th>类型</th>
                      <th>注释</th>
                    </tr>
                  </thead>
                  <tbody>
                    {previewTable.columns.slice(0, 30).map((c) => (
                      <tr key={c.name}>
                        <td className="mono">{c.name}</td>
                        <td className="mono">{c.data_type}</td>
                        <td>{c.comment || "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </>
            ) : (
              <div style={{ fontSize: 12, color: "var(--text-muted)" }}>点击左侧表查看字段与注释</div>
            )}
          </div>
        </div>
      </section>

      <section className="turn-card" style={{ marginBottom: 0 }}>
        <div className="turn-header">
          <div>
            <div className="turn-question">2. 上传非规范业务说明 → 安全净化与 AI 自动建模</div>
            <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 4 }}>
              支持上传零散 Markdown/文本口径说明，系统会自动剥离 HTML/脚本、拦截提示词注入后再结合真实表字段生成标准化草案。
            </div>
          </div>
          <div style={{ display: "flex", gap: 8 }}>
            <label className="icon-btn" style={{ cursor: "pointer" }}>
              <FileUp size={13} /> 上传 .docx/.md/.txt
              <input
                type="file"
                accept=".md,.markdown,.txt,.docx"
                style={{ display: "none" }}
                onChange={(e) => handleFileUpload(e.target.files?.[0]).catch((err) => setNotice({ ok: false, text: err instanceof Error ? err.message : "读取文档失败" }))}
              />
            </label>
            <button className="send-btn" onClick={handleGenerateDraft} disabled={busy !== null}>
              <Sparkles size={13} style={{ marginRight: 5, verticalAlign: "-2px" }} />
              {busy === "draft" ? "净化建模中…" : "净化并生成草案"}
            </button>
          </div>
        </div>

        <div style={{ display: "flex", gap: 8, marginBottom: 10, alignItems: "center" }}>
          <span style={{ fontSize: 12, color: "var(--text-muted)" }}>目标语义域标识：</span>
          <input
            value={domainName}
            onChange={(e) => setDomainName(e.target.value)}
            className="mono"
            style={{
              width: 200,
              padding: "5px 8px",
              borderRadius: 6,
              border: "1px solid var(--border)",
              background: "var(--bg)",
              color: "var(--text)",
              fontSize: 12,
            }}
          />
          <span style={{ fontSize: 12, color: "var(--text-muted)" }}>
            已选表：{selectedTables.join(", ") || "无"}
          </span>
        </div>

        <textarea
          value={rawDocText}
          onChange={(e) => setRawDocText(e.target.value)}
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

      {draft && (
        <section className="turn-card" style={{ marginBottom: 0 }}>
          <div className="turn-header">
            <div>
              <div className="turn-question">3. 净化审计、门禁校验与一键热发布</div>
              <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 4 }}>
                发布前可手工微调下方 YAML 与标准化业务词典；<code className="mono">sqlglot</code> 将拦截不存在的物理列。
              </div>
            </div>
            <div style={{ display: "flex", gap: 8 }}>
              <button className="icon-btn" onClick={handleToggleDiff}>
                {showDiff ? "隐藏变更对比" : "与当前线上 YAML 对比"}
              </button>
              <button className="send-btn" onClick={handlePublish} disabled={busy !== null}>
                <Rocket size={13} style={{ marginRight: 5, verticalAlign: "-2px" }} />
                {busy === "publish" ? "发布中…" : "校验并热发布"}
              </button>
            </div>
          </div>

          {showDiff && liveYaml !== null && (
            <pre
              className="sql-block mono"
              style={{ maxHeight: 220, overflowY: "auto", marginBottom: 12, fontSize: 11.5 }}
            >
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
            <div
              className="sql-block"
              style={{ marginBottom: 10, borderLeft: "3px solid var(--accent)", background: "var(--accent-soft)" }}
            >
              <div style={{ display: "flex", alignItems: "center", gap: 6, fontWeight: 600 }}>
                <ShieldAlert size={14} color="var(--accent)" /> 文档安全净化报告
              </div>
              {draft.sanitized.warnings.map((w, i) => (
                <div key={i} style={{ fontSize: 12, marginTop: 4 }}>{w}</div>
              ))}
              {draft.sanitized.blocked_patterns.map((b, i) => (
                <div key={i} className="mono" style={{ fontSize: 11, color: "var(--accent)", marginTop: 3 }}>
                  已拦截：{b}
                </div>
              ))}
            </div>
          )}

          <div
            className="sql-block"
            style={{
              marginBottom: 12,
              borderLeft: `3px solid ${draft.audit.passed ? "var(--governed)" : "var(--accent)"}`,
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: 6, fontWeight: 600 }}>
              {draft.audit.passed ? (
                <CheckCircle2 size={14} color="var(--governed)" />
              ) : (
                <AlertTriangle size={14} color="var(--accent)" />
              )}
              <span>
                {draft.audit.passed ? "物理表与 SQL 公式门禁校验通过" : "发现校验告警或错误，请核对修正后发布"}
              </span>
            </div>
            {draft.audit.issues.map((iss, idx) => (
              <div key={idx} style={{ fontSize: 12, marginTop: 4 }}>
                [{iss.severity}] <span className="mono">{iss.target}</span>：{iss.message}
              </div>
            ))}
          </div>

          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
            <div>
              <strong style={{ fontSize: 12 }}>语义模型草案 (domain.yaml)</strong>
              <textarea
                className="yaml-editor"
                style={{ minHeight: 280, marginTop: 6 }}
                value={yamlText}
                onChange={(e) => setYamlText(e.target.value)}
                spellCheck={false}
              />
            </div>
            <div>
              <strong style={{ fontSize: 12 }}>标准化口径文档 (business_glossary.md)</strong>
              <textarea
                className="yaml-editor"
                style={{ minHeight: 280, marginTop: 6 }}
                value={glossaryMd}
                onChange={(e) => setGlossaryMd(e.target.value)}
                spellCheck={false}
              />
            </div>
          </div>
        </section>
      )}
    </div>
  );
}
