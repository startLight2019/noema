import { useEffect, useMemo, useState } from "react";
import { CheckSquare, Command, LayoutGrid, Search, SunMoon, TrendingUp } from "lucide-react";
import type { TrustedAssetItem } from "../types";

export type MainTabKey = "ask" | "board" | "why" | "admin";
export type AdminSubTabKey =
  | "studio"
  | "semantic"
  | "policies"
  | "models"
  | "embed"
  | "calibration"
  | "audit"
  | "harness";

interface Props {
  open: boolean;
  assets: TrustedAssetItem[];
  isAdmin?: boolean;
  onClose: () => void;
  onRunQuestion: (question: string) => void;
  onSwitchTab: (tab: MainTabKey, adminSub?: AdminSubTabKey) => void;
  onToggleTheme: () => void;
}

interface PaletteCommand {
  id: string;
  group: string;
  label: string;
  hint?: string;
  keywords: string;
  kind: "asset" | "nav" | "theme";
  run: () => void;
}

export function CommandPalette({
  open,
  assets,
  isAdmin = true,
  onClose,
  onRunQuestion,
  onSwitchTab,
  onToggleTheme,
}: Props) {
  const [query, setQuery] = useState("");
  const [activeIdx, setActiveIdx] = useState(0);

  const allCommands = useMemo<PaletteCommand[]>(() => {
    const assetCmds: PaletteCommand[] = assets.map((asset) => ({
      id: `asset-${asset.id}`,
      group: "认证资产（零 LLM 幻觉直出）",
      label: `★ ${asset.title}`,
      hint: "直接运行",
      keywords: `${asset.title} ${asset.trigger_phrases.join(" ")}`,
      kind: "asset",
      run: () => onRunQuestion(asset.trigger_phrases[0]),
    }));

    const navCmds: PaletteCommand[] = [
      {
        id: "nav-ask",
        group: "工作台主视图",
        label: "切换到「问数台」",
        keywords: "问数台 ask 对话",
        kind: "nav",
        run: () => onSwitchTab("ask"),
      },
      {
        id: "nav-board",
        group: "工作台主视图",
        label: "切换到「活看板与异动巡检」",
        keywords: "活看板 bento board pulse 巡检",
        kind: "nav",
        run: () => onSwitchTab("board"),
      },
      {
        id: "nav-why",
        group: "工作台主视图",
        label: "切换到「Why 根因调查」",
        keywords: "根因调查 why 归因 归因分析",
        kind: "nav",
        run: () => onSwitchTab("why"),
      },
    ];

    const adminCmds: PaletteCommand[] = isAdmin
      ? [
          {
            id: "admin-studio",
            group: "数据治理后台",
            label: "数据接入与物理选表",
            keywords: "studio 数据接入 数据库 选表 建模",
            kind: "nav",
            run: () => onSwitchTab("admin", "studio"),
          },
          {
            id: "admin-semantic",
            group: "数据治理后台",
            label: "打开语义模型 YAML 双向编辑器",
            keywords: "semantic yaml 语义建模 回滚",
            kind: "nav",
            run: () => onSwitchTab("admin", "semantic"),
          },
          {
            id: "admin-policies",
            group: "数据治理后台",
            label: "权限中心与行级权限策略",
            keywords: "policies 权限 rls 脱敏 角色",
            kind: "nav",
            run: () => onSwitchTab("admin", "policies"),
          },
          {
            id: "admin-embed",
            group: "数据治理后台",
            label: "嵌入分发（iframe / JS Snippet）",
            keywords: "embed 嵌入 iframe jwt 门户",
            kind: "nav",
            run: () => onSwitchTab("admin", "embed"),
          },
          {
            id: "admin-models",
            group: "数据治理后台",
            label: "大模型接入与优先级管理",
            keywords: "models llm 大模型 api key",
            kind: "nav",
            run: () => onSwitchTab("admin", "models"),
          },
          {
            id: "admin-calibration",
            group: "数据治理后台",
            label: "查看点踩与口径校准队列",
            keywords: "calibration 校准 黄金示例 反馈",
            kind: "nav",
            run: () => onSwitchTab("admin", "calibration"),
          },
          {
            id: "admin-audit",
            group: "数据治理后台",
            label: "审计报表与系统实时日志",
            keywords: "audit logs 审计 导出 合规",
            kind: "nav",
            run: () => onSwitchTab("admin", "audit"),
          },
          {
            id: "admin-harness",
            group: "数据治理后台",
            label: "运行 Agent Harness 评测门禁",
            keywords: "harness 评测 65 门禁 诊断",
            kind: "nav",
            run: () => onSwitchTab("admin", "harness"),
          },
        ]
      : [];

    const themeCmd: PaletteCommand = {
      id: "sys-theme",
      group: "系统偏好",
      label: "切换宣纸亮色 / 炭黑暗色主题",
      keywords: "theme dark light 主题 暗黑 宣纸",
      kind: "theme",
      run: onToggleTheme,
    };

    return [...assetCmds, ...navCmds, ...adminCmds, themeCmd];
  }, [assets, isAdmin, onRunQuestion, onSwitchTab, onToggleTheme]);

  const q = query.trim().toLowerCase();
  const filtered = useMemo(
    () =>
      allCommands.filter(
        (cmd) =>
          !q ||
          cmd.label.toLowerCase().includes(q) ||
          cmd.keywords.toLowerCase().includes(q) ||
          cmd.group.toLowerCase().includes(q),
      ),
    [allCommands, q],
  );

  useEffect(() => {
    setActiveIdx(0);
  }, [q, open]);

  if (!open) return null;

  const safeIdx = filtered.length > 0 ? Math.min(activeIdx, filtered.length - 1) : -1;

  const execute = (cmd: PaletteCommand | undefined) => {
    if (!cmd) return;
    cmd.run();
    setQuery("");
    onClose();
  };

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div
        className="modal-box"
        role="dialog"
        aria-modal="true"
        aria-label="快捷指令与认证资产"
        onClick={(e) => e.stopPropagation()}
      >
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: 10,
            padding: "12px 16px",
            borderBottom: "1px solid var(--border)",
          }}
        >
          <Search size={15} color="var(--text-muted)" />
          <input
            autoFocus
            aria-label="搜索认证资产模板或快捷指令"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "ArrowDown" && filtered.length > 0) {
                e.preventDefault();
                setActiveIdx((i) => (i + 1) % filtered.length);
              } else if (e.key === "ArrowUp" && filtered.length > 0) {
                e.preventDefault();
                setActiveIdx((i) => (i - 1 + filtered.length) % filtered.length);
              } else if (e.key === "Enter" && safeIdx >= 0) {
                e.preventDefault();
                execute(filtered[safeIdx]);
              } else if (e.key === "Escape") {
                e.preventDefault();
                onClose();
              }
            }}
            placeholder="搜索认证资产模板、页面或治理指令…"
            style={{
              flex: 1,
              border: "none",
              background: "transparent",
              color: "var(--text)",
              fontSize: 14,
              outline: "none",
            }}
          />
          <kbd>ESC</kbd>
        </div>

        <div role="listbox" aria-label="快捷指令结果" style={{ padding: 8, maxHeight: 360, overflowY: "auto" }}>
          {filtered.length === 0 ? (
            <div style={{ padding: "18px 10px", textAlign: "center", fontSize: 13, color: "var(--text-muted)" }}>
              未找到匹配的资产或快捷指令
            </div>
          ) : (
            filtered.map((cmd, idx) => {
              const showGroup = idx === 0 || filtered[idx - 1].group !== cmd.group;
              const selected = idx === safeIdx;
              return (
                <div key={cmd.id}>
                  {showGroup && (
                    <div
                      style={{
                        fontSize: 12,
                        color: "var(--text-muted)",
                        padding: idx === 0 ? "4px 10px" : "8px 10px 4px",
                        borderTop: idx === 0 ? "none" : "1px solid var(--border)",
                        marginTop: idx === 0 ? 0 : 6,
                      }}
                    >
                      {cmd.group}
                    </div>
                  )}
                  <button
                    type="button"
                    role="option"
                    aria-selected={selected}
                    className={`mention-item ${selected ? "selected" : ""}`}
                    onMouseEnter={() => setActiveIdx(idx)}
                    onClick={() => execute(cmd)}
                  >
                    <span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
                      {cmd.id === "nav-board" ? (
                        <LayoutGrid size={13} color="var(--text-muted)" />
                      ) : cmd.id === "nav-why" ? (
                        <TrendingUp size={13} color="var(--text-muted)" />
                      ) : cmd.id === "admin-calibration" ? (
                        <CheckSquare size={13} color="var(--text-muted)" />
                      ) : cmd.kind === "theme" ? (
                        <SunMoon size={13} color="var(--text-muted)" />
                      ) : cmd.kind === "nav" ? (
                        <Command size={13} color="var(--text-muted)" />
                      ) : null}
                      <span>{cmd.label}</span>
                    </span>
                    {cmd.hint && (
                      <span style={{ fontSize: 12, color: "var(--governed)" }}>{cmd.hint}</span>
                    )}
                  </button>
                </div>
              );
            })
          )}
        </div>
      </div>
    </div>
  );
}
