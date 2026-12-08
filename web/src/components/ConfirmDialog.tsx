import { useEffect } from "react";
import { AlertTriangle, X } from "lucide-react";

interface Props {
  open: boolean;
  title: string;
  description: string;
  confirmLabel?: string;
  cancelLabel?: string;
  danger?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
}

export function ConfirmDialog({
  open,
  title,
  description,
  confirmLabel = "确认执行",
  cancelLabel = "取消",
  danger = true,
  onConfirm,
  onCancel,
}: Props) {
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onCancel();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onCancel]);

  if (!open) return null;

  return (
    <div className="modal-backdrop" onClick={onCancel}>
      <div
        className="modal-box"
        role="alertdialog"
        aria-modal="true"
        aria-labelledby="confirm-dialog-title"
        aria-describedby="confirm-dialog-desc"
        style={{ maxWidth: 440, padding: 20 }}
        onClick={(e) => e.stopPropagation()}
      >
        <div style={{ display: "flex", alignItems: "flex-start", justifyContent: "space-between", gap: 10 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <AlertTriangle size={18} color={danger ? "var(--danger)" : "var(--exploratory)"} />
            <h3 id="confirm-dialog-title" style={{ margin: 0, fontSize: 16 }}>
              {title}
            </h3>
          </div>
          <button type="button" className="icon-btn" onClick={onCancel} aria-label="关闭确认框">
            <X size={13} />
          </button>
        </div>
        <p
          id="confirm-dialog-desc"
          style={{ margin: "12px 0 18px", fontSize: 13.5, color: "var(--text-muted)", lineHeight: 1.6 }}
        >
          {description}
        </p>
        <div style={{ display: "flex", justifyContent: "flex-end", gap: 8 }}>
          <button type="button" className="icon-btn" onClick={onCancel}>
            {cancelLabel}
          </button>
          <button
            type="button"
            className="send-btn"
            style={
              danger
                ? { background: "var(--danger)", color: "#ffffff" }
                : undefined
            }
            onClick={onConfirm}
          >
            {confirmLabel}
          </button>
        </div>
      </div>
    </div>
  );
}
