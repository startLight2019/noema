import { lazy, Suspense } from "react";
import { AlertTriangle, Download, Pin, RotateCcw, ShieldCheck } from "lucide-react";
import { exportResultXlsx, pinBoardCard } from "../api";
import type { DatasetMeta, QueryContract, TurnItem } from "../types";
import { errorBadgeText } from "../utils/workbench";
import { AgentTimeline } from "./AgentTimeline";
import { QueryPills } from "./QueryPills";
import { notifyToast } from "./ToastHost";

const LazyChartView = lazy(() => import("./ChartView"));

interface Props {
  turn: TurnItem;
  dark: boolean;
  primaryDataset?: DatasetMeta;
  drawerActive: boolean;
  isPinned: boolean;
  onPinned: (turnId: string) => void;
  onGoBoard: () => void;
  onToggleDrawer: (turnId: string) => void;
  onRunQuestion: (q: string) => void;
  onPillChange: (turnId: string, nextContract: QueryContract) => void;
  onDrill: (turn: TurnItem, mode: "filter" | "breakdown", val: string) => void;
}

export function TurnCard({
  turn,
  dark,
  primaryDataset,
  drawerActive,
  isPinned,
  onPinned,
  onGoBoard,
  onToggleDrawer,
  onRunQuestion,
  onPillChange,
  onDrill,
}: Props) {
  return (
    <article className="turn-card">
      <div className="turn-header">
        <h3 className="turn-question">{turn.question}</h3>
        {!turn.loading && (
          <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
            {turn.columns.length > 0 && (
              <button
                className="icon-btn"
                onClick={() => {
                  exportResultXlsx({
                    title: turn.question || "noema_report",
                    question: turn.question,
                    columns: turn.columns,
                    rows: turn.rows,
                    sql: turn.compiled?.sql,
                    track: turn.source,
                    snapshot_hash: turn.snapshot_hash,
                  })
                    .then(() => notifyToast({ ok: true, text: "已导出带口径与审计说明的 Excel 工作簿。" }))
                    .catch((err) =>
                      notifyToast({
                        ok: false,
                        text: err instanceof Error ? err.message : "导出 Excel 失败",
                      }),
                    );
                }}
              >
                <Download size={12} /> 导出 Excel
              </button>
            )}
            {turn.contract && (
              <button
                className="icon-btn"
                disabled={isPinned}
                onClick={() => {
                  if (!turn.contract) return;
                  pinBoardCard(turn.question, turn.contract)
                    .then(() => {
                      onPinned(turn.id);
                      notifyToast({
                        ok: true,
                        text: "已将该分析卡片固定到「活看板」，支持自动刷新与巡检。",
                        actionLabel: "去活看板查看 →",
                        onAction: onGoBoard,
                      });
                    })
                    .catch((err) =>
                      notifyToast({
                        ok: false,
                        text: err instanceof Error ? err.message : "固定卡片失败",
                      }),
                    );
                }}
              >
                <Pin size={12} /> {isPinned ? "已固定" : "Pin 到活看板"}
              </button>
            )}
            <button
              className={`badge ${turn.source}`}
              aria-expanded={drawerActive}
              style={
                drawerActive
                  ? { boxShadow: "0 0 0 2px color-mix(in srgb, var(--governed) 35%, transparent)" }
                  : undefined
              }
              onClick={() => (turn.compiled || turn.error_detail) && onToggleDrawer(turn.id)}
            >
              {turn.source === "error" ? <AlertTriangle size={13} /> : <ShieldCheck size={13} />}
              {turn.source === "trusted_asset"
                ? "认证资产 · 证据"
                : turn.source === "governed"
                  ? "治理口径 · 证据"
                  : turn.source === "exploratory"
                    ? "探索 SQL · 证据"
                    : turn.source === "clarify"
                      ? "待澄清"
                      : errorBadgeText(turn.error_detail)}
            </button>
          </div>
        )}
      </div>

      <AgentTimeline
        steps={turn.timeline}
        loading={turn.loading}
        failed={turn.source === "error"}
        startedAt={turn.startedAt}
        totalMs={turn.totalMs}
      />

      {turn.clarification && (
        <div className="clarify-card">
          <strong>{turn.clarification.question}</strong>
          <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 4 }}>
            {turn.clarification.reason}
          </div>
          <div className="clarify-options">
            {turn.clarification.options.map((opt) => (
              <button
                key={opt.id}
                className="clarify-btn"
                onClick={() => onRunQuestion(`${turn.question}（${opt.label}）`)}
              >
                {opt.label}
              </button>
            ))}
          </div>
        </div>
      )}

      {!turn.loading && turn.source === "error" ? (
        <div className="status-banner err" style={{ marginBottom: 8 }}>
          <div style={{ fontWeight: 600, color: "var(--text)" }}>{turn.summary}</div>
          {turn.error_detail?.hint && (
            <div style={{ color: "var(--text-muted)", marginTop: 6, lineHeight: 1.55 }}>
              建议：{turn.error_detail.hint}
            </div>
          )}
          <div style={{ display: "flex", alignItems: "center", flexWrap: "wrap", gap: 8, marginTop: 10 }}>
            {turn.error_detail && (
              <>
                <span className="mono" style={{ fontSize: 12, color: "var(--text-muted)" }}>
                  Trace: {turn.error_detail.trace_id}
                </span>
                <button className="icon-btn" onClick={() => onToggleDrawer(turn.id)}>
                  查看完整诊断
                </button>
              </>
            )}
            <button className="icon-btn" onClick={() => onRunQuestion(turn.question)}>
              <RotateCcw size={12} /> 重试提问
            </button>
          </div>
        </div>
      ) : (
        !turn.loading && turn.summary && <div className="turn-insight-callout">{turn.summary}</div>
      )}

      {!turn.loading && turn.contract && primaryDataset && (
        <QueryPills
          contract={turn.contract}
          dataset={primaryDataset}
          onChange={(next) => onPillChange(turn.id, next)}
        />
      )}

      {!turn.loading && turn.columns.length > 0 && (
        <Suspense fallback={<div className="status-banner">正在按需加载图表组件…</div>}>
          <LazyChartView
            columns={turn.columns}
            rows={turn.rows}
            dark={dark}
            dataset={primaryDataset}
            question={turn.question}
            onDrill={(mode, val) => onDrill(turn, mode, val)}
          />
        </Suspense>
      )}

      {!turn.loading && turn.suggestions && turn.suggestions.length > 0 && (
        <div className="turn-followups">
          <span className="turn-followups-label">继续追问</span>
          {turn.suggestions.map((q) => (
            <button key={q} className="followup-chip" onClick={() => onRunQuestion(q)}>
              {q}
            </button>
          ))}
        </div>
      )}
    </article>
  );
}
