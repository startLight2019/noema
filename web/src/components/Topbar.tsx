import type { RefObject } from "react";
import {
  ChevronDown,
  Command,
  HelpCircle,
  LogOut,
  Moon,
  PanelLeft,
  Play,
  ShieldCheck,
  SlidersHorizontal,
  Sun,
} from "lucide-react";
import {
  switchActiveModel,
  type AuthUserInfo,
  type ModelsState,
  type WorkspaceStatus,
} from "../api";
import type { RolePolicyItem, SemanticDomainMeta } from "../types";
import { formatDomainDisplay } from "../utils/workbench";
import type { AdminSubTabKey, MainTabKey } from "./CommandPalette";

interface Props {
  tab: MainTabKey;
  isDesktopWide: boolean;
  railOpen: boolean;
  dark: boolean;
  isAdmin: boolean;
  isDemoWorkspace: boolean;
  workspaceSwitching: boolean;
  domain: SemanticDomainMeta | null;
  workspaceStatus: WorkspaceStatus | null;
  modelsState: ModelsState;
  authMode: "dev" | "jwt" | "oidc";
  authUser: AuthUserInfo | null;
  roles: RolePolicyItem[];
  activeRole: string;
  roleShortLabel: string;
  modelShortLabel: string;
  studioBusyLabel: string | null;
  envMenuOpen: boolean;
  guideOpen: boolean;
  envMenuRef: RefObject<HTMLDivElement | null>;
  onToggleRailOrHistory: () => void;
  onGoHome: () => void;
  onSwitchTab: (next: MainTabKey, adminSub?: AdminSubTabKey) => void;
  onOpenPalette: () => void;
  onToggleEnvMenu: () => void;
  onCloseEnvMenu: () => void;
  onRoleSwitch: (roleId: string) => void;
  onModelsStateChange: (next: ModelsState) => void;
  onEnableDemo: () => void;
  onDisableDemo: () => void;
  onToggleGuide: () => void;
  onToggleTheme: () => void;
  onLogout?: () => void;
}

export function Topbar({
  tab,
  isDesktopWide,
  railOpen,
  dark,
  isAdmin,
  isDemoWorkspace,
  workspaceSwitching,
  domain,
  workspaceStatus,
  modelsState,
  authMode,
  authUser,
  roles,
  activeRole,
  roleShortLabel,
  modelShortLabel,
  studioBusyLabel,
  envMenuOpen,
  guideOpen,
  envMenuRef,
  onToggleRailOrHistory,
  onGoHome,
  onSwitchTab,
  onOpenPalette,
  onToggleEnvMenu,
  onCloseEnvMenu,
  onRoleSwitch,
  onModelsStateChange,
  onEnableDemo,
  onDisableDemo,
  onToggleGuide,
  onToggleTheme,
  onLogout,
}: Props) {
  const isTokenAuth = authMode !== "dev";

  return (
    <header className="topbar">
      <div className="brand">
        <button
          type="button"
          className="icon-btn"
          style={{ height: 28, padding: "0 8px" }}
          onClick={onToggleRailOrHistory}
          title={
            tab === "ask" && isDesktopWide
              ? railOpen
                ? "收起左侧工作台栏"
                : "展开左侧工作台栏"
              : "历史对话与收藏夹"
          }
          aria-label="切换工作台侧栏或历史对话"
        >
          <PanelLeft size={13} /> 历史
        </button>
        <button
          type="button"
          className="brand-title"
          title="返回问数台首页"
          onClick={onGoHome}
          style={{ display: "inline-flex", alignItems: "center", gap: 7 }}
        >
          <span className="brand-mark" aria-hidden="true">N</span>
          Noema
        </button>
        {isAdmin ? (
          <button
            type="button"
            className="brand-sub"
            title={`点击前往数据接入与建模 · ${domain?.domain || "workspace"}${modelsState.datasource ? ` · ${modelsState.datasource}` : ""}`}
            onClick={() => onSwitchTab("admin", "studio")}
          >
            格物问数 · {formatDomainDisplay(domain, workspaceStatus)}
          </button>
        ) : (
          <span
            className="brand-sub"
            title={`格物问数 · ${formatDomainDisplay(domain, workspaceStatus)}${modelsState.datasource ? ` · ${modelsState.datasource}` : ""}`}
          >
            格物问数 · {formatDomainDisplay(domain, workspaceStatus)}
          </span>
        )}
      </div>

      <nav className="nav-tabs">
        <button className={`nav-tab ${tab === "ask" ? "active" : ""}`} onClick={() => onSwitchTab("ask")}>
          问数台
        </button>
        <button className={`nav-tab ${tab === "board" ? "active" : ""}`} onClick={() => onSwitchTab("board")}>
          活看板
        </button>
        <button className={`nav-tab ${tab === "why" ? "active" : ""}`} onClick={() => onSwitchTab("why")}>
          根因调查
        </button>
        {isAdmin && (
          <button
            className={`nav-tab ${tab === "admin" ? "active" : ""}`}
            onClick={() => onSwitchTab("admin")}
          >
            治理台
            {studioBusyLabel && (
              <span style={{ marginLeft: 4, fontSize: 12, color: "var(--governed)" }}>
                · {studioBusyLabel}
              </span>
            )}
          </button>
        )}
      </nav>

      <div className="topbar-actions">
        <button
          type="button"
          className="icon-btn"
          onClick={onOpenPalette}
          title="认证资产与快捷指令 (⌘K)"
          aria-label="打开认证资产与快捷指令"
        >
          <Command size={13} /> K
        </button>

        <div className="env-menu-wrap" ref={envMenuRef}>
          <button
            type="button"
            className={`env-menu-trigger ${!isTokenAuth && activeRole !== "ADMIN" ? "restricted" : ""}`}
            aria-expanded={envMenuOpen}
            aria-haspopup="dialog"
            onClick={onToggleEnvMenu}
            title={isTokenAuth ? "查看当前登录身份、大模型或上手引导" : "切换角色视角、大模型或新手引导"}
          >
            <SlidersHorizontal size={13} />
            <span>
              {isTokenAuth && authUser ? authUser.user_id : roleShortLabel} · {modelShortLabel}
            </span>
            <ChevronDown size={12} />
          </button>

          {envMenuOpen && (
            <div className="env-popover" role="dialog" aria-label="工作区视角与模型配置">
              {isTokenAuth ? (
                <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                  <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", fontSize: 12.5 }}>
                    <span style={{ color: "var(--text-muted)" }}>已登录身份</span>
                    <span className="badge governed" style={{ cursor: "default" }}>
                      <ShieldCheck size={12} /> {authUser?.user_id || authMode.toUpperCase()}
                    </span>
                  </div>
                  {authUser && (
                    <div style={{ fontSize: 12, color: "var(--text-muted)" }}>
                      角色：<span className="mono">{authUser.roles.join(", ") || "未分配"}</span>
                    </div>
                  )}
                </div>
              ) : (
                roles.length > 0 && (
                  <label className="studio-field">
                    <span>问数角色视角（验证行权限与脱敏）</span>
                    <select
                      id="role-switcher"
                      name="role_switcher"
                      value={activeRole}
                      onChange={(e) => {
                        if (e.target.value === "__MANAGE_ROLES__") {
                          onSwitchTab("admin", "policies");
                          onCloseEnvMenu();
                          return;
                        }
                        onRoleSwitch(e.target.value);
                        onCloseEnvMenu();
                      }}
                    >
                      {roles.map((r) => (
                        <option key={r.role_id} value={r.role_id}>
                          {r.display_name}
                        </option>
                      ))}
                      {isAdmin && <option value="__MANAGE_ROLES__">＋ 自定义 / 管理视角…</option>}
                    </select>
                  </label>
                )
              )}

              {modelsState.mode === "llm" && modelsState.models.length > 0 ? (
                <label className="studio-field">
                  <span>推理大模型</span>
                  <select
                    id="model-switcher"
                    name="model_switcher"
                    value={modelsState.active_model}
                    onChange={(e) => {
                      if (e.target.value === "__MANAGE_MODELS__") {
                        onSwitchTab("admin", "models");
                        onCloseEnvMenu();
                        return;
                      }
                      switchActiveModel(e.target.value)
                        .then(onModelsStateChange)
                        .catch(() => {});
                      onCloseEnvMenu();
                    }}
                  >
                    {modelsState.models.map((m) => (
                      <option key={m} value={m}>
                        {m}
                      </option>
                    ))}
                    {isAdmin && <option value="__MANAGE_MODELS__">＋ 配置 / 追加模型…</option>}
                  </select>
                </label>
              ) : (
                <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                  <span style={{ fontSize: 12, color: "var(--text-muted)" }}>
                    {isDemoWorkspace
                      ? "当前运行于内置「演示规划器」（仅支持演示沙箱）"
                      : "当前尚未配置推理大模型，接入自有库前请先配置。"}
                  </span>
                  {isAdmin && (
                    <button
                      type="button"
                      className="icon-btn"
                      style={{ justifyContent: "center" }}
                      onClick={() => {
                        onSwitchTab("admin", "models");
                        onCloseEnvMenu();
                      }}
                    >
                      去配置大模型接入…
                    </button>
                  )}
                </div>
              )}

              <div
                style={{
                  paddingTop: 10,
                  borderTop: "1px solid var(--border)",
                  display: "flex",
                  flexDirection: "column",
                  gap: 6,
                }}
              >
                {isAdmin && (
                  <button
                    type="button"
                    className="icon-btn"
                    style={{
                      justifyContent: "center",
                      borderColor: isDemoWorkspace ? "var(--accent)" : "var(--governed)",
                      color: isDemoWorkspace ? "var(--accent)" : "var(--governed)",
                    }}
                    disabled={workspaceSwitching}
                    onClick={() => {
                      onCloseEnvMenu();
                      if (isDemoWorkspace) {
                        onDisableDemo();
                      } else {
                        onEnableDemo();
                      }
                    }}
                  >
                    <Play size={12} />
                    {isDemoWorkspace ? "退出演示，回到我的工作区" : "一键试用演示沙箱"}
                  </button>
                )}
                <button
                  type="button"
                  className="icon-btn"
                  style={{
                    justifyContent: "center",
                    borderColor: guideOpen ? "var(--governed)" : undefined,
                    color: guideOpen ? "var(--governed)" : undefined,
                  }}
                  onClick={() => {
                    onToggleGuide();
                    onCloseEnvMenu();
                  }}
                >
                  <HelpCircle size={13} />
                  {guideOpen ? "收起上手引导" : "3 分钟上手引导"}
                </button>
                {isTokenAuth && onLogout && (
                  <button
                    type="button"
                    className="icon-btn"
                    style={{ justifyContent: "center", color: "var(--accent)" }}
                    onClick={() => {
                      onCloseEnvMenu();
                      onLogout();
                    }}
                  >
                    <LogOut size={13} /> 退出登录
                  </button>
                )}
              </div>
            </div>
          )}
        </div>

        <button type="button" className="icon-btn" onClick={onToggleTheme} aria-label="切换主题">
          {dark ? <Sun size={13} /> : <Moon size={13} />}
        </button>
      </div>
    </header>
  );
}
