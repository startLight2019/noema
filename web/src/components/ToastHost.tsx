import { useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, X } from "lucide-react";

export interface ToastPayload {
  ok: boolean;
  text: string;
  actionLabel?: string;
  onAction?: () => void;
  durationMs?: number;
}

interface ToastItem extends ToastPayload {
  id: number;
}

type Listener = (item: ToastItem) => void;

const listeners = new Set<Listener>();
let nextToastId = 1;

export function notifyToast(payload: ToastPayload): void {
  const item: ToastItem = { ...payload, id: nextToastId++ };
  listeners.forEach((fn) => fn(item));
}

export function ToastHost() {
  const [items, setItems] = useState<ToastItem[]>([]);

  useEffect(() => {
    const onAdd: Listener = (item) => {
      setItems((prev) => [...prev.slice(-2), item]);
      const ttl = item.durationMs ?? (item.ok ? (item.actionLabel ? 10000 : 5500) : 0);
      if (ttl > 0) {
        window.setTimeout(() => {
          setItems((prev) => prev.filter((t) => t.id !== item.id));
        }, ttl);
      }
    };
    listeners.add(onAdd);
    return () => {
      listeners.delete(onAdd);
    };
  }, []);

  if (items.length === 0) return null;

  const dismiss = (id: number) => {
    setItems((prev) => prev.filter((t) => t.id !== id));
  };

  return (
    <div className="toast-stack" role="status" aria-live="polite">
      {items.map((t) => (
        <div key={t.id} className={`toast-item ${t.ok ? "ok" : "err"}`}>
          <div style={{ display: "flex", alignItems: "flex-start", gap: 8, flex: 1, minWidth: 0 }}>
            {t.ok ? (
              <CheckCircle2 size={15} color="var(--governed)" style={{ flexShrink: 0, marginTop: 2 }} />
            ) : (
              <AlertTriangle size={15} color="var(--accent)" style={{ flexShrink: 0, marginTop: 2 }} />
            )}
            <div style={{ fontSize: 12.5, lineHeight: 1.5, color: "var(--text)" }}>{t.text}</div>
          </div>
          <div style={{ display: "flex", alignItems: "center", gap: 6, flexShrink: 0 }}>
            {t.actionLabel && t.onAction && (
              <button
                type="button"
                className="send-btn"
                style={{ padding: "4px 10px", fontSize: 11.5, whiteSpace: "nowrap" }}
                onClick={() => {
                  const cb = t.onAction;
                  dismiss(t.id);
                  cb?.();
                }}
              >
                {t.actionLabel}
              </button>
            )}
            <button
              type="button"
              className="icon-btn"
              style={{ padding: "3px 5px", border: "none" }}
              onClick={() => dismiss(t.id)}
              aria-label="关闭提示"
            >
              <X size={13} />
            </button>
          </div>
        </div>
      ))}
    </div>
  );
}
