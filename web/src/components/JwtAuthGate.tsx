import { useState, type FormEvent } from "react";
import { KeyRound, Moon, ShieldCheck, Sun } from "lucide-react";
import { clearAuthTokens, fetchAuthMe, setAuthTokens, type AuthUserInfo } from "../api";

interface Props {
  authMode: "jwt" | "oidc";
  dark: boolean;
  expiredNotice?: string;
  onToggleTheme: () => void;
  onAuthenticated: (user: AuthUserInfo) => void;
}

export function JwtAuthGate({
  authMode,
  dark,
  expiredNotice,
  onToggleTheme,
  onAuthenticated,
}: Props) {
  const [accessInput, setAccessInput] = useState("");
  const [refreshInput, setRefreshInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(expiredNotice || "");

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    const token = accessInput.trim();
    if (!token) {
      setError("请输入有效的 Bearer Access JWT。");
      return;
    }
    setBusy(true);
    setError("");
    setAuthTokens(token, refreshInput.trim() || undefined);
    try {
      const user = await fetchAuthMe();
      onAuthenticated(user);
    } catch (err) {
      clearAuthTokens();
      setError(err instanceof Error ? err.message : "令牌校验失败，请检查签名与有效期。");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand">
          <span className="brand-title" style={{ display: "inline-flex", alignItems: "center", gap: 7 }}>
            <span className="brand-mark" aria-hidden="true">N</span>
            Noema
          </span>
          <span className="brand-sub">格物问数 · 安全鉴权门禁</span>
        </div>
        <div className="topbar-actions">
          <button type="button" className="icon-btn" onClick={onToggleTheme} aria-label="切换主题">
            {dark ? <Sun size={13} /> : <Moon size={13} />}
          </button>
        </div>
      </header>

      <main className="main-container" style={{ maxWidth: 560, paddingTop: 48 }}>
        <section className="hero-empty" style={{ textAlign: "left", padding: "28px 30px" }}>
          <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 8 }}>
            <span className="badge governed" style={{ cursor: "default" }}>
              <ShieldCheck size={13} /> {authMode.toUpperCase()} 生产鉴权已开启
            </span>
          </div>
          <h1 style={{ fontSize: 22, marginBottom: 8 }}>登录 Noema 可信问数工作台</h1>
          <p style={{ margin: "0 0 18px", fontSize: 13 }}>
            当前服务端运行在 <code className="mono">NOEMA_AUTH_MODE={authMode}</code>，仅接受携带有效签名令牌的会话请求。认证凭证仅缓存在当前标签页的 <code className="mono">sessionStorage</code> 中，并在过期时自动尝试续期。
          </p>

          {error && (
            <div className="status-banner err" role="alert" style={{ marginBottom: 14 }}>
              {error}
            </div>
          )}

          <form onSubmit={handleSubmit} style={{ display: "flex", flexDirection: "column", gap: 12 }}>
            <label className="studio-field">
              <span>Access JWT（必填）</span>
              <textarea
                id="jwt-access-input"
                name="access_jwt"
                className="mono"
                rows={3}
                value={accessInput}
                onChange={(e) => setAccessInput(e.target.value)}
                placeholder="粘贴由管理员或 OIDC IdP 签发的 Bearer Access Token..."
                style={{ fontSize: 12, resize: "vertical" }}
              />
            </label>

            <label className="studio-field">
              <span>Refresh JWT（可选，用于过期自动续期）</span>
              <input
                id="jwt-refresh-input"
                name="refresh_jwt"
                type="password"
                className="mono"
                value={refreshInput}
                onChange={(e) => setRefreshInput(e.target.value)}
                placeholder="可选：传入 refresh_token"
                style={{ fontSize: 12 }}
              />
            </label>

            <div style={{ display: "flex", justifyContent: "flex-end", marginTop: 4 }}>
              <button
                type="submit"
                className="send-btn"
                disabled={busy}
                style={{ display: "inline-flex", alignItems: "center", gap: 6, padding: "8px 18px" }}
              >
                <KeyRound size={14} />
                {busy ? "验证身份中…" : "验证并进入工作台"}
              </button>
            </div>
          </form>
        </section>
      </main>
    </div>
  );
}
