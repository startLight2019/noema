import { useState } from "react";
import { CheckSquare, Command, Search, SunMoon } from "lucide-react";
import type { TrustedAssetItem } from "../types";

interface Props {
  open: boolean;
  assets: TrustedAssetItem[];
  isAdmin?: boolean;
  onClose: () => void;
  onRunQuestion: (question: string) => void;
  onSwitchTab: (tab: "ask" | "semantic" | "calibration") => void;
  onToggleTheme: () => void;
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
  if (!open) return null;

  const q = query.trim().toLowerCase();
  const matchedAssets = assets.filter(
    (a) =>
      !q ||
      a.title.toLowerCase().includes(q) ||
      a.trigger_phrases.some((p) => p.toLowerCase().includes(q)),
  );

  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal-box" onClick={(e) => e.stopPropagation()}>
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
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="搜索认证资产模板或快捷指令…"
            style={{
              flex: 1,
              border: "none",
              background: "transparent",
              color: "var(--text)",
              fontSize: 14,
              outline: "none",
            }}
          />
          <span className="mono" style={{ fontSize: 11, color: "var(--text-muted)" }}>
            ESC
          </span>
        </div>

        <div style={{ padding: 8, maxHeight: 340, overflowY: "auto" }}>
          <div style={{ fontSize: 11, color: "var(--text-muted)", padding: "4px 10px" }}>
            认证资产（零 LLM 幻觉直出）
          </div>
          {matchedAssets.map((asset) => (
            <button
              key={asset.id}
              className="mention-item"
              onClick={() => {
                onRunQuestion(asset.trigger_phrases[0]);
                onClose();
              }}
            >
              <span>★ {asset.title}</span>
              <span style={{ fontSize: 11, color: "var(--governed)" }}>直接运行</span>
            </button>
          ))}

          <div
            style={{
              fontSize: 11,
              color: "var(--text-muted)",
              padding: "8px 10px 4px",
              borderTop: "1px solid var(--border)",
              marginTop: 6,
            }}
          >
            工作台快捷指令
          </div>
          {isAdmin && (
            <>
              <button
                className="mention-item"
                onClick={() => {
                  onSwitchTab("semantic");
                  onClose();
                }}
              >
                <span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
                  <Command size={13} color="var(--text-muted)" />
                  打开语义模型 YAML 双向编辑器
                </span>
              </button>
              <button
                className="mention-item"
                onClick={() => {
                  onSwitchTab("calibration");
                  onClose();
                }}
              >
                <span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
                  <CheckSquare size={13} color="var(--text-muted)" />
                  查看点踩校准队列
                </span>
              </button>
            </>
          )}
          <button
            className="mention-item"
            onClick={() => {
              onToggleTheme();
              onClose();
            }}
          >
            <span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
              <SunMoon size={13} color="var(--text-muted)" />
              切换宣纸亮色 / 炭黑暗色主题
            </span>
          </button>
        </div>
      </div>
    </div>
  );
}
