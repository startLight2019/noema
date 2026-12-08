import { useEffect, useState } from "react";
import { Check, Copy, ExternalLink, KeyRound } from "lucide-react";
import {
  fetchDomainMetrics,
  fetchRoles,
  issueEmbedToken,
  type EmbedTokenResponse,
} from "../api";
import type { RolePolicyItem, SemanticDomainMeta } from "../types";
import { notifyToast } from "./ToastHost";

export function EmbedGeneratorView() {
  const [roles, setRoles] = useState<RolePolicyItem[]>([]);
  const [domain, setDomain] = useState<SemanticDomainMeta | null>(null);
  const [userId, setUserId] = useState("embed_viewer");
  const [selectedRole, setSelectedRole] = useState("REGIONAL_ANALYST");
  const [selectedDatasets, setSelectedDatasets] = useState<string[]>([]);
  const [ttlSeconds, setTtlSeconds] = useState(3600);
  const [theme, setTheme] = useState<"light" | "dark">("light");
  const [title, setTitle] = useState("销售分析助手");
  const [originsText, setOriginsText] = useState("");
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<EmbedTokenResponse | null>(null);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  useEffect(() => {
    fetchRoles()
      .then((list) => {
        setRoles(list);
        if (list.length > 0 && !list.some((r) => r.role_id === selectedRole)) {
          setSelectedRole(list[0].role_id);
        }
      })
      .catch(() => {});
    fetchDomainMetrics().then(setDomain).catch(() => {});
  }, []);

  const toggleDataset = (name: string) => {
    setSelectedDatasets((prev) =>
      prev.includes(name) ? prev.filter((d) => d !== name) : [...prev, name],
    );
  };

  const handleIssue = async () => {
    setBusy(true);
    try {
      const origins = originsText
        .split(/[,，\n]/)
        .map((s) => s.trim())
        .filter(Boolean);
      const issued = await issueEmbedToken({
        user_id: userId.trim() || "embed_viewer",
        roles: [selectedRole],
        allowed_datasets: selectedDatasets.length > 0 ? selectedDatasets : null,
        ttl_seconds: ttlSeconds,
        allowed_origins: origins,
        theme,
        title: title.trim(),
      });
      setResult(issued);
      notifyToast({ ok: true, text: "已签发受限嵌入令牌与集成代码。" });
    } catch (err) {
      notifyToast({ ok: false, text: err instanceof Error ? err.message : "签发失败" });
    } finally {
      setBusy(false);
    }
  };

  const copyText = async (key: string, value: string) => {
    await navigator.clipboard.writeText(value);
    setCopiedKey(key);
    setTimeout(() => setCopiedKey(null), 1600);
  };

  return (
    <div className="turn-card">
      <div className="turn-header">
        <div>
          <div className="turn-question">嵌入分发与免登录直通（iframe / JS Snippet）</div>
          <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 4 }}>
            签发受限 Embed JWT：自动禁用探索 SQL、强制绑定角色行权限与可选数据集范围，支持内嵌 Dify/门户/CRM。
          </div>
        </div>
        <button className="send-btn" onClick={handleIssue} disabled={busy}>
          <KeyRound size={13} style={{ marginRight: 5, verticalAlign: "-2px" }} />
          {busy ? "签发中…" : "生成嵌入令牌"}
        </button>
      </div>

      <div className="studio-form-grid" style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(220px, 1fr))", gap: 12, marginBottom: 14 }}>
        <label className="studio-field">
          <span>嵌入用户标识 (sub)</span>
          <input value={userId} onChange={(e) => setUserId(e.target.value)} placeholder="embed_viewer" />
        </label>
        <label className="studio-field">
          <span>绑定安全角色 (RLS/脱敏)</span>
          <select value={selectedRole} onChange={(e) => setSelectedRole(e.target.value)}>
            {roles.map((r) => (
              <option key={r.role_id} value={r.role_id}>
                {r.display_name} ({r.role_id})
              </option>
            ))}
          </select>
        </label>
        <label className="studio-field">
          <span>有效期</span>
          <select value={ttlSeconds} onChange={(e) => setTtlSeconds(Number(e.target.value))}>
            <option value={3600}>1 小时</option>
            <option value={21600}>6 小时</option>
            <option value={86400}>24 小时</option>
          </select>
        </label>
        <label className="studio-field">
          <span>默认主题</span>
          <select value={theme} onChange={(e) => setTheme(e.target.value as "light" | "dark")}>
            <option value="light">浅色 (light)</option>
            <option value="dark">深色 (dark)</option>
          </select>
        </label>
        <label className="studio-field">
          <span>顶栏展示标题</span>
          <input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="销售分析助手" />
        </label>
        <label className="studio-field">
          <span>允许 Origin（可选，逗号分隔）</span>
          <input
            value={originsText}
            onChange={(e) => setOriginsText(e.target.value)}
            placeholder="https://portal.example.com"
          />
        </label>
      </div>

      {domain && domain.datasets.length > 0 && (
        <div style={{ marginBottom: 14 }}>
          <div style={{ fontSize: 12, color: "var(--text-muted)", marginBottom: 6 }}>
            进一步收紧可查数据集（不选则继承所选角色全部权限）：
          </div>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
            {domain.datasets.map((ds) => {
              const checked = selectedDatasets.includes(ds.name);
              return (
                <label key={ds.name} className="pill" style={{ cursor: "pointer" }}>
                  <input
                    type="checkbox"
                    checked={checked}
                    onChange={() => toggleDataset(ds.name)}
                  />
                  <span>{ds.name}</span>
                </label>
              );
            })}
          </div>
        </div>
      )}

      {result && (
        <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
          <div className="embed-code-box">
            <div className="embed-code-head">
              <strong>1. 免登录精简会话直通链接（有效期至 {result.expires_at.slice(0, 19).replace("T", " ")} UTC）</strong>
              <div style={{ display: "flex", gap: 6 }}>
                <a
                  href={result.embed_url}
                  target="_blank"
                  rel="noreferrer"
                  className="icon-btn"
                  style={{ textDecoration: "none" }}
                >
                  <ExternalLink size={12} /> 新窗口预览
                </a>
                <button className="icon-btn" onClick={() => copyText("url", result.embed_url)}>
                  {copiedKey === "url" ? <Check size={12} /> : <Copy size={12} />} 复制链接
                </button>
              </div>
            </div>
            <pre className="sql-block mono">{result.embed_url}</pre>
          </div>

          <div className="embed-code-box">
            <div className="embed-code-head">
              <strong>2. iframe 嵌入代码</strong>
              <button className="icon-btn" onClick={() => copyText("iframe", result.iframe_html)}>
                {copiedKey === "iframe" ? <Check size={12} /> : <Copy size={12} />} 复制
              </button>
            </div>
            <pre className="sql-block mono">{result.iframe_html}</pre>
          </div>

          <div className="embed-code-box">
            <div className="embed-code-head">
              <strong>3. JS Snippet 嵌入（加 data-mode="floating" 可一键变右下角气泡浮窗）</strong>
              <button className="icon-btn" onClick={() => copyText("script", result.script_snippet)}>
                {copiedKey === "script" ? <Check size={12} /> : <Copy size={12} />} 复制
              </button>
            </div>
            <pre className="sql-block mono">{result.script_snippet}</pre>
          </div>
        </div>
      )}
    </div>
  );
}
