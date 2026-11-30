import { useEffect, useMemo, useState } from "react";
import { Command, Moon, Pin, ShieldCheck, Sparkles, Sun } from "lucide-react";
import {
  executeContractDirect,
  fetchDomainMetrics,
  fetchModels,
  fetchTrustedAssets,
  pinBoardCard,
  streamNaturalQuery,
  switchActiveModel,
  type ModelsState,
} from "./api";
import { BentoBoard } from "./components/BentoBoard";
import { ChartView } from "./components/ChartView";
import { CommandPalette } from "./components/CommandPalette";
import { EvidenceDrawer } from "./components/EvidenceDrawer";
import { CalibrationQueueView, SemanticEditorView } from "./components/GovernanceViews";
import { QueryPills } from "./components/QueryPills";
import { WhyPanel } from "./components/WhyPanel";
import type {
  ClarificationPayload,
  CompiledMeta,
  DocCitation,
  QueryContract,
  SemanticDomainMeta,
  TrustedAssetItem,
  TurnItem,
} from "./types";

const STARTERS = [
  "各大区成交额",
  "按月看成交额和订单量趋势",
  "按渠道拆呢",
  "看看大客户上个月表现",
];

export function App() {
  const [dark, setDark] = useState(false);
  const [tab, setTab] = useState<"ask" | "board" | "why" | "semantic" | "calibration">("ask");
  const [pinnedIds, setPinnedIds] = useState<Record<string, boolean>>({});
  const [sessionId] = useState(() => `web-${Math.random().toString(36).slice(2, 8)}`);
  const [domain, setDomain] = useState<SemanticDomainMeta | null>(null);
  const [assets, setAssets] = useState<TrustedAssetItem[]>([]);
  const [modelsState, setModelsState] = useState<ModelsState>({
    mode: "demo",
    active_model: "RuleBasedDemoLlm",
    models: [],
  });
  const [turns, setTurns] = useState<TurnItem[]>([]);
  const [input, setInput] = useState("");
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [drawerTurnId, setDrawerTurnId] = useState<string | null>(null);

  const loadMeta = () => {
    fetchDomainMetrics().then(setDomain).catch(() => {});
    fetchTrustedAssets().then(setAssets).catch(() => {});
    fetchModels().then(setModelsState).catch(() => {});
  };

  useEffect(() => {
    loadMeta();
  }, []);

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", dark ? "dark" : "light");
  }, [dark]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPaletteOpen((v) => !v);
      } else if (e.key === "Escape") {
        setPaletteOpen(false);
        setDrawerTurnId(null);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const mentionCandidates = useMemo(() => {
    const atIndex = input.lastIndexOf("@");
    if (atIndex === -1 || !domain) return [];
    const filter = input.slice(atIndex + 1).trim().toLowerCase();
    const ds = domain.datasets[0];
    if (!ds) return [];
    const all = [
      ...ds.metrics.map((m) => ({ key: m.name, label: m.label, kind: "指标" })),
      ...ds.dimensions.map((d) => ({ key: d.name, label: d.aliases[0] || d.name, kind: "维度" })),
    ];
    return all.filter(
      (item) =>
        !filter ||
        item.label.toLowerCase().includes(filter) ||
        item.key.toLowerCase().includes(filter),
    );
  }, [input, domain]);

  const runQuestion = async (rawQuestion: string) => {
    const question = rawQuestion.trim();
    if (!question) return;
    setTab("ask");
    setInput("");
    const id = `t-${Date.now()}`;
    setTurns((prev) => [
      ...prev,
      {
        id,
        question,
        loading: true,
        steps: ["已连接 AG-UI 事件流…"],
        source: "governed",
        summary: "",
        contract: null,
        compiled: null,
        columns: [],
        rows: [],
        snapshot_hash: "",
        doc_citations: [],
        clarification: null,
      },
    ]);

    try {
      await streamNaturalQuery(sessionId, question, (eventType, payload) => {
        setTurns((prev) =>
          prev.map((t) => {
            if (t.id !== id) return t;
            if (eventType === "STEP_STARTED") {
              return { ...t, steps: [...t.steps, `执行阶段: ${String(payload.step || "")}`] };
            }
            if (eventType === "CUSTOM" && payload.name === "clarification") {
              return {
                ...t,
                loading: false,
                source: "clarify",
                clarification: payload as unknown as ClarificationPayload,
              };
            }
            if (eventType === "CUSTOM" && payload.name === "result_snapshot") {
              return {
                ...t,
                loading: false,
                source: (payload.source as TurnItem["source"]) || "governed",
                summary: String(payload.summary || ""),
                contract: (payload.contract as QueryContract | null) || null,
                compiled: (payload.compiled as CompiledMeta | null) || null,
                columns: (payload.columns as string[]) || [],
                rows: (payload.rows as Record<string, unknown>[]) || [],
                snapshot_hash: String(payload.snapshot_hash || ""),
                doc_citations: (payload.doc_citations as DocCitation[]) || [],
              };
            }
            if (eventType === "RUN_ERROR") {
              return {
                ...t,
                loading: false,
                source: "error",
                summary: String(payload.error || "执行失败"),
              };
            }
            if (eventType === "RUN_FINISHED") {
              return { ...t, loading: false };
            }
            return t;
          }),
        );
      });
    } catch (err) {
      setTurns((prev) =>
        prev.map((t) =>
          t.id === id
            ? {
                ...t,
                loading: false,
                source: "error",
                summary: err instanceof Error ? err.message : "请求失败",
              }
            : t,
        ),
      );
    }
  };

  const handlePillChange = async (turnId: string, nextContract: QueryContract) => {
    const res = await executeContractDirect(nextContract);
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
              summary: "已通过可编辑查询胶囊确定性重算（0 LLM 耗时）",
            }
          : t,
      ),
    );
  };

  const activeDrawerTurn = turns.find((t) => t.id === drawerTurnId) || null;
  const primaryDataset = domain?.datasets[0];

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand">
          <span className="brand-title">Noema</span>
          <span className="brand-sub">格物问数 · {domain?.domain || "loading"}</span>
        </div>

        <nav className="nav-tabs">
          <button className={`nav-tab ${tab === "ask" ? "active" : ""}`} onClick={() => setTab("ask")}>
            问数台
          </button>
          <button className={`nav-tab ${tab === "board" ? "active" : ""}`} onClick={() => setTab("board")}>
            活看板 · Pulse
          </button>
          <button className={`nav-tab ${tab === "why" ? "active" : ""}`} onClick={() => setTab("why")}>
            根因调查
          </button>
          <button
            className={`nav-tab ${tab === "semantic" ? "active" : ""}`}
            onClick={() => setTab("semantic")}
          >
            语义建模
          </button>
          <button
            className={`nav-tab ${tab === "calibration" ? "active" : ""}`}
            onClick={() => setTab("calibration")}
          >
            校准队列
          </button>
        </nav>

        <div className="topbar-actions">
          {modelsState.mode === "llm" && modelsState.models.length > 0 ? (
            <label className="pill" style={{ padding: "4px 8px" }}>
              <span style={{ color: "var(--governed)", fontWeight: 600 }}>LLM</span>
              <select
                value={modelsState.active_model}
                onChange={(e) => {
                  switchActiveModel(e.target.value)
                    .then((next) => setModelsState(next))
                    .catch(() => {});
                }}
              >
                {modelsState.models.map((m) => (
                  <option key={m} value={m}>
                    {m}
                  </option>
                ))}
              </select>
            </label>
          ) : (
            <span className="badge exploratory" style={{ cursor: "default" }}>
              演示规划器
            </span>
          )}
          <button className="icon-btn" onClick={() => setPaletteOpen(true)}>
            <Command size={13} /> ⌘K
          </button>
          <button className="icon-btn" onClick={() => setDark((d) => !d)}>
            {dark ? <Sun size={13} /> : <Moon size={13} />}
          </button>
        </div>
      </header>

      <main className="main-container">
        {tab === "board" && (
          <BentoBoard dataset={primaryDataset} onJumpToWhy={() => setTab("why")} />
        )}
        {tab === "why" && <WhyPanel dataset={primaryDataset} />}
        {tab === "semantic" && <SemanticEditorView onDomainUpdated={loadMeta} />}
        {tab === "calibration" && <CalibrationQueueView />}

        {tab === "ask" && turns.length === 0 && (
          <section className="hero-empty">
            <h1>言必有据，问数求真</h1>
            <p>
              契约优先（Contract-first）的双轨数据智能体。输入 <code>@</code> 可联想已治理指标与维度，按{" "}
              <code>⌘K</code> 唤起认证资产面板。
            </p>
            <div className="starter-grid">
              {STARTERS.map((q) => (
                <button key={q} className="starter-chip" onClick={() => runQuestion(q)}>
                  {q}
                </button>
              ))}
            </div>
          </section>
        )}

        {tab === "ask" &&
          turns.map((turn) => (
            <article key={turn.id} className="turn-card">
              <div className="turn-header">
                <span className="turn-question">{turn.question}</span>
                {!turn.loading && (
                  <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                    {turn.contract && (
                      <button
                        className="icon-btn"
                        disabled={Boolean(pinnedIds[turn.id])}
                        onClick={() => {
                          if (!turn.contract) return;
                          pinBoardCard(turn.question, turn.contract)
                            .then(() => setPinnedIds((p) => ({ ...p, [turn.id]: true })))
                            .catch(() => {});
                        }}
                      >
                        <Pin size={12} /> {pinnedIds[turn.id] ? "已固定" : "Pin 到活看板"}
                      </button>
                    )}
                    <button
                      className={`badge ${turn.source}`}
                      onClick={() => turn.compiled && setDrawerTurnId(turn.id)}
                    >
                      <ShieldCheck size={13} />
                      {turn.source === "trusted_asset"
                        ? "认证资产 · 证据"
                        : turn.source === "governed"
                          ? "治理口径 · 证据"
                          : turn.source === "exploratory"
                            ? "探索 SQL · 证据"
                            : turn.source === "clarify"
                              ? "待澄清"
                              : "已拦截"}
                    </button>
                  </div>
                )}
              </div>

              {turn.loading && (
                <div className="track-line">
                  <Sparkles size={13} /> {turn.steps[turn.steps.length - 1]}
                </div>
              )}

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
                        onClick={() => runQuestion(`${turn.question}（${opt.label}）`)}
                      >
                        {opt.label}
                      </button>
                    ))}
                  </div>
                </div>
              )}

              {!turn.loading && turn.contract && primaryDataset && (
                <QueryPills
                  contract={turn.contract}
                  dataset={primaryDataset}
                  onChange={(next) => handlePillChange(turn.id, next)}
                />
              )}

              {!turn.loading && turn.summary && (
                <div style={{ fontSize: 13, color: "var(--text-muted)", marginBottom: 12 }}>
                  {turn.summary}
                </div>
              )}

              {!turn.loading && turn.columns.length > 0 && (
                <ChartView
                  columns={turn.columns}
                  rows={turn.rows}
                  dark={dark}
                  onDrill={(mode, val) => {
                    if (mode === "filter") {
                      runQuestion(`只看${val}`);
                    } else {
                      const curDim = turn.contract?.dimensions[0];
                      const nextDim =
                        primaryDataset?.dimensions.find(
                          (d) => d.name !== curDim && d.type === "string",
                        )?.aliases[0] || "渠道";
                      runQuestion(`只看${val}，改按${nextDim}拆解`);
                    }
                  }}
                />
              )}
            </article>
          ))}
      </main>

      {tab === "ask" && (
        <div className="composer-dock">
          <div className="composer-wrap">
            {mentionCandidates.length > 0 && (
              <div className="mention-menu">
                {mentionCandidates.map((item) => (
                  <button
                    key={item.key}
                    className="mention-item"
                    onClick={() => {
                      const idx = input.lastIndexOf("@");
                      setInput(`${input.slice(0, idx)}${item.label} `);
                    }}
                  >
                    <span>{item.label}</span>
                    <span className="mono" style={{ fontSize: 11, color: "var(--text-muted)" }}>
                      {item.kind} · {item.key}
                    </span>
                  </button>
                ))}
              </div>
            )}

            <form
              className="composer-box"
              onSubmit={(e) => {
                e.preventDefault();
                runQuestion(input);
              }}
            >
              <input
                value={input}
                onChange={(e) => setInput(e.target.value)}
                placeholder="输入业务问题（支持追问，输入 @ 联想治理指标，⌘K 唤起认证资产）…"
              />
              <button className="send-btn" type="submit" disabled={!input.trim()}>
                提问
              </button>
            </form>
          </div>
        </div>
      )}

      <EvidenceDrawer
        turn={activeDrawerTurn}
        sessionId={sessionId}
        onClose={() => setDrawerTurnId(null)}
        onFeedbackSaved={() => {}}
      />

      <CommandPalette
        open={paletteOpen}
        assets={assets}
        onClose={() => setPaletteOpen(false)}
        onRunQuestion={runQuestion}
        onSwitchTab={setTab}
        onToggleTheme={() => setDark((d) => !d)}
      />
    </div>
  );
}
