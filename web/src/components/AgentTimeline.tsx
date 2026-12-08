import { useEffect, useState } from "react";
import { AlertTriangle, Check, ChevronDown, ChevronRight, RotateCw, X } from "lucide-react";
import type { ProgressStep } from "../types";

interface Props {
  steps: ProgressStep[];
  loading: boolean;
  failed: boolean;
  startedAt: number;
  totalMs?: number;
}

function fmt(ms: number): string {
  return ms < 1000 ? `${Math.max(0, Math.round(ms))}ms` : `${(ms / 1000).toFixed(1)}s`;
}

function isWarn(step: ProgressStep): boolean {
  return step.step.startsWith("llm_retry_") || step.step.startsWith("self_correct_");
}

export function AgentTimeline({ steps, loading, failed, startedAt, totalMs }: Props) {
  const [open, setOpen] = useState(true);
  const [now, setNow] = useState(() => Date.now());

  useEffect(() => {
    if (!loading) return;
    const timer = window.setInterval(() => setNow(Date.now()), 100);
    return () => window.clearInterval(timer);
  }, [loading]);

  useEffect(() => {
    setOpen(loading || failed);
  }, [loading, failed]);

  if (steps.length === 0) return null;

  const realSteps = steps.filter((s) => s.step !== "connect");
  const activeStep = [...steps].reverse().find((s) => s.status === "running");
  const liveTotal = fmt(now - startedAt);
  const header = loading
    ? `${activeStep ? activeStep.label : "智能体处理中…"} · 已耗时 ${liveTotal}`
    : failed
      ? `执行中断 · 共 ${realSteps.length} 步`
      : `已完成 · 共 ${realSteps.length} 步${totalMs !== undefined ? ` · 总耗时 ${fmt(totalMs)}` : ""}`;

  const triggerClass = loading || failed ? "agent-timeline-head" : "agent-timeline-compact-btn";

  return (
    <div
      className={
        loading || failed
          ? `agent-timeline ${failed ? "failed" : ""} ${loading ? "live" : ""}`
          : "agent-timeline-compact"
      }
    >
      <button type="button" className={triggerClass} onClick={() => setOpen((v) => !v)}>
        {open ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
        {loading ? (
          <RotateCw size={13} className="spin" />
        ) : failed ? (
          <AlertTriangle size={13} color="var(--accent)" />
        ) : (
          <Check size={13} color="var(--governed)" />
        )}
        <span className="agent-timeline-label">{header}</span>
      </button>
      {open && (
        <ol className="agent-steps">
          {steps.map((s) => {
            const warn = isWarn(s);
            const running = s.status === "running";
            const elapsed = running ? now - s.startedAt : s.durationMs;
            return (
              <li key={s.key} className={`agent-step ${s.status} ${warn ? "warn" : ""}`}>
                <span className="agent-step-icon">
                  {running ? (
                    <RotateCw size={12} className="spin" />
                  ) : s.status === "error" ? (
                    <X size={12} />
                  ) : warn ? (
                    <AlertTriangle size={12} />
                  ) : (
                    <Check size={12} />
                  )}
                </span>
                <div className="agent-step-body">
                  <div className="agent-step-title">
                    <span>{s.label}</span>
                    {(running || elapsed > 0) && (
                      <span className="agent-step-time mono">{fmt(elapsed)}</span>
                    )}
                  </div>
                  {s.detail && (
                    <div className={`agent-step-detail ${s.step === "compile" ? "mono" : ""}`}>
                      {s.detail}
                    </div>
                  )}
                </div>
              </li>
            );
          })}
        </ol>
      )}
    </div>
  );
}
