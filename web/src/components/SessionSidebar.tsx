import { useState } from "react";
import { MessageSquarePlus, Pin, Star, Trash2, X } from "lucide-react";
import { ConfirmDialog } from "./ConfirmDialog";
import type { SessionSummaryItem } from "../types";

interface Props {
  open: boolean;
  sessions: SessionSummaryItem[];
  activeSessionId: string;
  onClose: () => void;
  onNewChat: () => void;
  onSelectSession: (id: string) => void;
  onTogglePin: (id: string, nextPinned: boolean) => void;
  onDeleteSession: (id: string) => void;
}

export function SessionSidebar({
  open,
  sessions,
  activeSessionId,
  onClose,
  onNewChat,
  onSelectSession,
  onTogglePin,
  onDeleteSession,
}: Props) {
  const [pendingDeleteSession, setPendingDeleteSession] = useState<SessionSummaryItem | null>(null);
  if (!open) return null;

  return (
    <div className="history-backdrop" onClick={onClose}>
      <aside
        className="history-drawer"
        role="dialog"
        aria-modal="true"
        aria-label="历史对话与常用收藏"
        onClick={(e) => e.stopPropagation()}
      >
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            marginBottom: 12,
          }}
        >
          <strong style={{ fontSize: 15 }}>历史对话与常用收藏</strong>
          <div style={{ display: "flex", gap: 6 }}>
            <button
              className="icon-btn"
              onClick={() => {
                onNewChat();
                onClose();
              }}
            >
              <MessageSquarePlus size={13} /> 新对话
            </button>
            <button className="icon-btn" onClick={onClose} aria-label="关闭历史栏">
              <X size={13} />
            </button>
          </div>
        </div>

        <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
          {sessions.length === 0 ? (
            <div style={{ fontSize: 12, color: "var(--text-muted)", padding: "18px 8px", textAlign: "center" }}>
              暂无已保存对话，发送问题后将自动持久化（支持刷新恢复与连续追问）。
            </div>
          ) : (
            sessions.map((s) => {
              const active = s.id === activeSessionId;
              return (
                <div key={s.id} className={`session-row ${active ? "active" : ""}`}>
                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 8 }}>
                    <button
                      type="button"
                      className="session-select-btn"
                      onClick={() => {
                        onSelectSession(s.id);
                        onClose();
                      }}
                    >
                      <span
                        style={{
                          fontWeight: active ? 600 : 500,
                          overflow: "hidden",
                          textOverflow: "ellipsis",
                          display: "-webkit-box",
                          WebkitLineClamp: 2,
                          WebkitBoxOrient: "vertical",
                        }}
                      >
                        {s.is_pinned && (
                          <Pin size={11} style={{ marginRight: 4, verticalAlign: "-1px", color: "var(--accent)" }} />
                        )}
                        {s.title}
                      </span>
                    </button>
                    <div style={{ display: "flex", gap: 4, flexShrink: 0 }}>
                      <button
                        type="button"
                        className="pill-remove"
                        aria-label={s.is_pinned ? `取消收藏 ${s.title}` : `收藏置顶 ${s.title}`}
                        title={s.is_pinned ? "取消收藏置顶" : "收藏置顶"}
                        onClick={() => onTogglePin(s.id, !s.is_pinned)}
                      >
                        <Star
                          size={13}
                          fill={s.is_pinned ? "currentColor" : "none"}
                          color={s.is_pinned ? "var(--accent)" : "var(--text-muted)"}
                        />
                      </button>
                      <button
                        type="button"
                        className="pill-remove"
                        aria-label={`删除对话 ${s.title}`}
                        title="删除会话"
                        onClick={() => setPendingDeleteSession(s)}
                      >
                        <Trash2 size={13} />
                      </button>
                    </div>
                  </div>
                  <div className="mono" style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 4 }}>
                    {s.turn_count} 轮 · {s.updated_at.slice(0, 16).replace("T", " ")}
                  </div>
                </div>
              );
            })
          )}
        </div>
      </aside>
      <ConfirmDialog
        open={pendingDeleteSession !== null}
        title="确认删除历史对话"
        description={`确定删除对话「${pendingDeleteSession?.title || ""}」？删除后无法恢复历史查询记录与快照。`}
        confirmLabel="删除对话"
        danger
        onConfirm={() => {
          const id = pendingDeleteSession!.id;
          setPendingDeleteSession(null);
          onDeleteSession(id);
        }}
        onCancel={() => setPendingDeleteSession(null)}
      />
    </div>
  );
}
