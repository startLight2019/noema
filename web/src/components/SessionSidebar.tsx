import { useState } from "react";
import { MessageSquarePlus, PanelLeftClose, Pin, Star, Trash2, X } from "lucide-react";
import { ConfirmDialog } from "./ConfirmDialog";
import type { SemanticDomainMeta, SessionSummaryItem } from "../types";

interface Props {
  open: boolean;
  variant?: "overlay" | "docked";
  sessions: SessionSummaryItem[];
  activeSessionId: string;
  domain?: SemanticDomainMeta | null;
  onClose: () => void;
  onNewChat: () => void;
  onSelectSession: (id: string) => void;
  onTogglePin: (id: string, nextPinned: boolean) => void;
  onDeleteSession: (id: string) => void;
  onInsertTerm?: (term: string) => void;
}

export function SessionSidebar({
  open,
  variant = "overlay",
  sessions,
  activeSessionId,
  domain,
  onClose,
  onNewChat,
  onSelectSession,
  onTogglePin,
  onDeleteSession,
  onInsertTerm,
}: Props) {
  const [pendingDeleteSession, setPendingDeleteSession] = useState<SessionSummaryItem | null>(null);
  if (!open) return null;

  const isDocked = variant === "docked";
  const primaryDs = domain?.datasets[0];

  const innerContent = (
    <>
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          marginBottom: isDocked ? 4 : 12,
          gap: 6,
        }}
      >
        <strong style={{ fontSize: isDocked ? 13.5 : 15 }}>
          {isDocked ? "工作台导航" : "历史对话与常用收藏"}
        </strong>
        <div style={{ display: "flex", gap: 6 }}>
          <button
            type="button"
            className="icon-btn"
            onClick={() => {
              onNewChat();
              if (!isDocked) onClose();
            }}
          >
            <MessageSquarePlus size={13} /> 新对话
          </button>
          <button
            type="button"
            className="icon-btn"
            onClick={onClose}
            aria-label={isDocked ? "收起左侧工作台栏" : "关闭历史栏"}
            title={isDocked ? "收起左侧栏" : "关闭"}
          >
            {isDocked ? <PanelLeftClose size={13} /> : <X size={13} />}
          </button>
        </div>
      </div>

      <div>
        {isDocked && (
          <div className="workbench-rail-section-title">
            <span>历史与收藏</span>
            <span>{sessions.length}</span>
          </div>
        )}
        <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
          {sessions.length === 0 ? (
            <div style={{ fontSize: 12, color: "var(--text-muted)", padding: "14px 8px", textAlign: "center" }}>
              暂无已保存对话，发送问题后将自动持久化。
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
                        if (!isDocked) onClose();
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
                    {s.turn_count} 轮 · {s.updated_at.slice(5, 16).replace("T", " ")}
                  </div>
                </div>
              );
            })
          )}
        </div>
      </div>

      {isDocked && primaryDs && (
        <div>
          <div className="workbench-rail-section-title">
            <span>指标与维度速查</span>
            <span>点击填入</span>
          </div>
          <div className="workbench-term-grid">
            {primaryDs.metrics.slice(0, 6).map((m) => (
              <button
                key={`m-${m.name}`}
                type="button"
                className="workbench-term-chip"
                title={`指标 ${m.label} (${m.name}) · 点击加入提问`}
                onClick={() => onInsertTerm?.(m.label)}
              >
                {m.label}
              </button>
            ))}
            {primaryDs.dimensions.slice(0, 6).map((d) => {
              const label = d.aliases[0] || d.name;
              return (
                <button
                  key={`d-${d.name}`}
                  type="button"
                  className="workbench-term-chip"
                  style={{ color: "var(--governed)" }}
                  title={`维度 ${label} (${d.name}) · 点击加入提问`}
                  onClick={() => onInsertTerm?.(label)}
                >
                  {label}
                </button>
              );
            })}
          </div>
        </div>
      )}
    </>
  );

  const confirmModal = (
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
  );

  if (isDocked) {
    return (
      <>
        <aside className="workbench-rail" aria-label="对话记录与治理指标速查">
          {innerContent}
        </aside>
        {confirmModal}
      </>
    );
  }

  return (
    <div className="history-backdrop" onClick={onClose}>
      <aside
        className="history-drawer"
        role="dialog"
        aria-modal="true"
        aria-label="历史对话与常用收藏"
        onClick={(e) => e.stopPropagation()}
      >
        {innerContent}
      </aside>
      {confirmModal}
    </div>
  );
}
