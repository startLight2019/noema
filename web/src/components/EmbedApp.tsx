import { useEffect, useMemo, useRef, useState } from "react";
import { AlertTriangle, ChevronDown, ChevronRight, Download, Moon, RotateCcw, ShieldCheck, Sun } from "lucide-react";
import {
  executeContractDirect,
  exportResultXlsx,
  fetchDomainMetrics,
  setAuthToken,
  streamNaturalQuery,
  verifyEmbedToken,
  type EmbedSessionInfo,
} from "../api";
import { AgentTimeline } from "./AgentTimeline";
import { ChartView } from "./ChartView";
import { QueryPills } from "./QueryPills";
import { notifyToast, ToastHost } from "./ToastHost";
import type {
  ClarificationPayload,
  CompiledMeta,
  DatasetMeta,
  DocCitation,
  ErrorDetail,
  ProgressStep,
  QueryContract,
  SemanticDomainMeta,
  TurnItem,
} from "../types";

function upsertStep(timeline: ProgressStep[], payload: Record<string, unknown>): ProgressStep[] {
  const step = String(payload.step || "");
  const attempt = Number(payload.attempt ?? 1);
  const key = `${step}:${attempt}`;
  const base = timeline.filter((s) => s.step !== "connect");
  const idx = base.findIndex((s) => s.key === key);
  const next: ProgressStep = {
    key,
    step,
    label: String(payload.label || step),
    detail: String(payload.detail || ""),
    status: (payload.status as ProgressStep["status"]) || "done",
    attempt,
    durationMs: Number(payload.duration_ms ?? 0),
    startedAt: idx >= 0 ? base[idx].startedAt : Date.now(),
  };
  if (idx >= 0) {
    const copy = base.slice();
    copy[idx] = next;
    return copy;
  }
  return [...base, next];
}

function settle(t: TurnItem, failed = false): TurnItem {
  const timeline = failed
    ? t.timeline.map((s) => (s.status === "running" ? { ...s, status: "error" as const } : s))
    : t.timeline;
  return { ...t, timeline, loading: false, totalMs: Date.now() - t.startedAt };
}

function buildEmbedStarters(dataset?: DatasetMeta): string[] {
  if (!dataset || dataset.metrics.length === 0) return ["各大区成交额", "按月看成交额趋势"];
  const m1 = dataset.metrics[0].label || dataset.metrics[0].name;
  const dim = dataset.dimensions.find((d) => d.name !== dataset.default_time_field);
  const d1 = dim?.aliases[0] || dim?.name;
  const items: string[] = [];
  if (d1) items.push(`各${d1}的${m1}总览`);
  if (dataset.default_time_field) items.push(`按月看${m1}趋势`);
  if (items.length === 0) items.push(`统计${m1}`);
  return items;
}

export function EmbedApp() {
  const initialQuery = useMemo(() => new URLSearchParams(window.location.search), []);
  const [dark, setDark] = useState(() => initialQuery.get("theme") === "dark");
  const customTitle = initialQuery.get("title") || "";
  const [sessionId, setSessionId] = useState(() => `emb-${Math.random().toString(36).slice(2, 8)}`);
  const [info, setInfo] = useState<EmbedSessionInfo | null>(null);
  const [authError, setAuthError] = useState<string | null>(null);
  const [domain, setDomain] = useState<SemanticDomainMeta | null>(null);
  const [turns, setTurns] = useState<TurnItem[]>([]);
  const [input, setInput] = useState("");
  const [openEvidence, setOpenEvidence] = useState<Record<string, boolean>>({});
  const autoAsked = useRef(false);

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", dark ? "dark" : "light");
  }, [dark]);

  useEffect(() => {
    const token = initialQuery.get("token") || "";
    if (!token) {
      setAuthError("缺少访问令牌（token 参数），请从集成系统重新生成嵌入链接。");
      return;
    }
    setAuthToken(token);
    const clean = new URLSearchParams(window.location.search);
    clean.delete("token");
    const nextSearch = clean.toString();
    window.history.replaceState({}, "", `${window.location.pathname}${nextSearch ? `?${nextSearch}` : ""}`);

    Promise.all([verifyEmbedToken(), fetchDomainMetrics()])
      .then(([verified, dom]) => {
        setInfo(verified);
        setDomain(dom);
        window.parent.postMessage({ type: "noema:ready", domain: verified.domain }, "*");
      })
      .catch((err) => {
        setAuthError(err instanceof Error ? err.message : "嵌入令牌验证失败");
      });
  }, [initialQuery]);

  const visibleDatasets = useMemo(() => {
    if (!domain) return [];
    if (!info?.allowed_datasets) return domain.datasets;
    const allow = new Set(info.allowed_datasets);
    return domain.datasets.filter((d) => allow.has(d.name));
  }, [domain, info]);

  const primaryDataset = visibleDatasets[0];
  const starters = buildEmbedStarters(primaryDataset);

  const runQuestion = async (rawQuestion: string) => {
    const question = rawQuestion.trim();
    if (!question) return;
    setInput("");
    const id = `emb-t-${Date.now()}`;
    setTurns((prev) => [
      ...prev,
      {
        id,
        question,
        loading: true,
        steps: [],
        timeline: [
          {
            key: "connect:1",
            step: "connect",
            label: "已连接事件流，正在准备…",
            detail: "",
            status: "running",
            attempt: 1,
            durationMs: 0,
            startedAt: Date.now(),
          },
        ],
        startedAt: Date.now(),
        source: "governed",
        summary: "",
        contract: null,
        compiled: null,
        columns: [],
        rows: [],
        snapshot_hash: "",
        doc_citations: [],
        clarification: null,
        error_detail: null,
      },
    ]);

    try {
      await streamNaturalQuery(sessionId, question, (eventType, payload) => {
        setTurns((prev) =>
          prev.map((t) => {
            if (t.id !== id) return t;
            if (eventType === "CUSTOM" && payload.name === "progress") {
              return { ...t, timeline: upsertStep(t.timeline, payload) };
            }
            if (eventType === "CUSTOM" && payload.name === "clarification") {
              return {
                ...settle(t),
                source: "clarify",
                clarification: payload as unknown as ClarificationPayload,
              };
            }
            if (eventType === "CUSTOM" && payload.name === "result_snapshot") {
              return {
                ...settle(t),
                source: (payload.source as TurnItem["source"]) || "governed",
                summary: String(payload.summary || ""),
                contract: (payload.contract as QueryContract | null) || null,
                compiled: (payload.compiled as CompiledMeta | null) || null,
                columns: (payload.columns as string[]) || [],
                rows: (payload.rows as Record<string, unknown>[]) || [],
                snapshot_hash: String(payload.snapshot_hash || ""),
                doc_citations: (payload.doc_citations as DocCitation[]) || [],
                suggestions: (payload.suggestions as string[]) || [],
              };
            }
            if (eventType === "RUN_ERROR") {
              return {
                ...settle(t, true),
                source: "error",
                summary: String(payload.error || "执行失败"),
                error_detail: (payload.error_detail as ErrorDetail | null) || null,
              };
            }
            if (eventType === "RUN_FINISHED") return t.loading ? settle(t) : t;
            return t;
          }),
        );
      });
    } catch (err) {
      setTurns((prev) =>
        prev.map((t) =>
          t.id === id
            ? { ...settle(t, true), source: "error", summary: err instanceof Error ? err.message : "请求失败" }
            : t,
        ),
      );
    }
  };

  useEffect(() => {
    const q = initialQuery.get("question")?.trim();
    if (info && q && !autoAsked.current) {
      autoAsked.current = true;
      void runQuestion(q);
    }
  }, [info, initialQuery]);

  const handlePillChange = async (turnId: string, nextContract: QueryContract) => {
    const began = performance.now();
    try {
      const res = await executeContractDirect(nextContract, sessionId);
      const cost = Math.round(performance.now() - began);
      setTurns((prev) =>
        prev.map((t) =>
          t.id === turnId
            ? {
                ...t,
                source: "governed",
                contract: nextContract,
                compiled: res.compiled,
                columns: res.columns,
                rows: res.rows,
                snapshot_hash: res.snapshot_hash,
                totalMs: cost,
                summary: "已通过可编辑胶囊确定性重算（0 LLM 耗时）",
              }
            : t,
        ),
      );
    } catch (err) {
      const msg = err instanceof Error ? err.message : "重算失败";
      setTurns((prev) => prev.map((t) => (t.id === turnId ? { ...t, source: "error", summary: msg } : t)));
    }
  };

  if (authError) {
    return (
      <div className="embed-shell">
        <main className="embed-main">
          <div className="turn-card" style={{ textAlign: "center", padding: 28 }}>
            <AlertTriangle size={24} color="var(--accent)" style={{ marginBottom: 8 }} />
            <div style={{ fontWeight: 700, marginBottom: 6 }}>嵌入会话鉴权未通过</div>
            <div style={{ fontSize: 13, color: "var(--text-muted)" }}>{authError}</div>
          </div>
        </main>
      </div>
    );
  }

  return (
    <div className="embed-shell">
      <header className="embed-topbar">
        <div className="brand">
          <span className="brand-title" style={{ fontSize: 16 }}>
            {customTitle || "Noema 格物问数"}
          </span>
          {info && (
            <span className="badge governed" title={`用户 ${info.user_id} · 受限治理视图`}>
              <ShieldCheck size={11} /> {info.roles.join(", ")}
            </span>
          )}
        </div>
        <div style={{ display: "flex", gap: 6 }}>
          <button
            className="icon-btn"
            onClick={() => {
              setSessionId(`emb-${Math.random().toString(36).slice(2, 8)}`);
              setTurns([]);
            }}
            title="新建嵌入会话"
          >
            <RotateCcw size={12} /> 新会话
          </button>
          <button className="icon-btn" onClick={() => setDark((d) => !d)} aria-label="切换主题">
            {dark ? <Sun size={12} /> : <Moon size={12} />}
          </button>
        </div>
      </header>

      <main className="embed-main">
        {turns.length === 0 && (
          <section className="hero-empty" style={{ padding: "28px 12px 16px" }}>
            <h1 style={{ fontSize: 24 }}>言必有据，问数求真</h1>
            <p style={{ fontSize: 13 }}>当前为受限嵌入分析视图，所有查询强制遵循服务端角色权限与脱敏策略。</p>
            <div className="starter-grid">
              {starters.map((q) => (
                <button key={q} className="starter-chip" onClick={() => runQuestion(q)}>
                  {q}
                </button>
              ))}
            </div>
          </section>
        )}

        {turns.map((turn) => {
          const ds =
            visibleDatasets.find((d) => d.name === turn.contract?.dataset) || primaryDataset;
          const evOpen = Boolean(openEvidence[turn.id]);
          return (
            <article key={turn.id} className="turn-card">
              <div className="turn-header">
                <span className="turn-question">{turn.question}</span>
                {!turn.loading && (
                  <div style={{ display: "flex", gap: 6 }}>
                    {turn.columns.length > 0 && (
                      <button
                        className="icon-btn"
                        onClick={() =>
                          exportResultXlsx({
                            title: turn.question || "noema_embed",
                            question: turn.question,
                            columns: turn.columns,
                            rows: turn.rows,
                            sql: turn.compiled?.sql,
                            track: turn.source,
                            snapshot_hash: turn.snapshot_hash,
                          })
                            .then(() => notifyToast({ ok: true, text: "已导出 Excel 工作簿。" }))
                            .catch((e) =>
                              notifyToast({ ok: false, text: e instanceof Error ? e.message : "导出失败" }),
                            )
                        }
                      >
                        <Download size={12} /> 导出
                      </button>
                    )}
                    {turn.compiled && (
                      <button
                        className={`badge ${turn.source}`}
                        onClick={() => setOpenEvidence((p) => ({ ...p, [turn.id]: !evOpen }))}
                      >
                        {evOpen ? <ChevronDown size={12} /> : <ChevronRight size={12} />} 证据 SQL
                      </button>
                    )}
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
                  <div className="clarify-options">
                    {turn.clarification.options.map((opt) => (
                      <button
                        key={opt.id}
                        className="clarify-btn"
                        onClick={() => runQuestion(`${turn.question}（${opt.label}）`)}
                      >
                        {opt.label}
                      </button>
                    ))}
                  </div>
                </div>
              )}

              {!turn.loading && turn.contract && ds && (
                <QueryPills
                  contract={turn.contract}
                  dataset={ds}
                  onChange={(next) => handlePillChange(turn.id, next)}
                />
              )}

              {!turn.loading && turn.summary && (
                <div style={{ fontSize: 13, color: "var(--text-muted)", marginBottom: 10, whiteSpace: "pre-line" }}>
                  {turn.summary}
                </div>
              )}

              {evOpen && turn.compiled && (
                <pre className="sql-block mono" style={{ marginBottom: 12 }}>
                  {`${turn.compiled.sql}\n-- 快照 Hash: ${turn.snapshot_hash}`}
                </pre>
              )}

              {!turn.loading && turn.suggestions && turn.suggestions.length > 0 && (
                <div style={{ display: "flex", flexWrap: "wrap", gap: 6, marginBottom: 10 }}>
                  {turn.suggestions.map((q) => (
                    <button key={q} className="starter-chip" onClick={() => runQuestion(q)}>
                      {q}
                    </button>
                  ))}
                </div>
              )}

              {!turn.loading && turn.columns.length > 0 && (
                <ChartView
                  columns={turn.columns}
                  rows={turn.rows}
                  dark={dark}
                  dataset={ds}
                  question={turn.question}
                  onDrill={(mode, val) =>
                    runQuestion(mode === "filter" ? `只看${val}` : `只看${val}，进一步拆解子维度`)
                  }
                />
              )}
            </article>
          );
        })}
      </main>

      <div className="composer-dock">
        <div className="composer-wrap" style={{ maxWidth: 920 }}>
          <form
            className="composer-box"
            onSubmit={(e) => {
              e.preventDefault();
              void runQuestion(input);
            }}
          >
            <input
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder="输入业务问题（免登录受限治理会话）…"
            />
            <button className="send-btn" type="submit" disabled={!input.trim()}>
              提问
            </button>
          </form>
        </div>
      </div>

      <ToastHost />
    </div>
  );
}
