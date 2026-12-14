import { useEffect, useMemo, useRef, useState } from "react";
import { AlertTriangle, CheckCircle2, ChevronDown, Command, Compass, Database, Download, FileText, HelpCircle, Moon, PanelLeft, Pin, Play, RotateCcw, ShieldCheck, SlidersHorizontal, Square, Sun } from "lucide-react";
import {
  deleteSessionRecord,
  disableDemoWorkspace,
  enableDemoWorkspace,
  executeContractDirect,
  exportResultXlsx,
  fetchDatasourceFreshness,
  fetchDomainMetrics,
  fetchModels,
  fetchRoles,
  fetchSessionDetail,
  fetchSessions,
  fetchTrustedAssets,
  fetchWorkspaceStatus,
  pinBoardCard,
  resetDemoWorkspace,
  setActiveUserRole,
  streamNaturalQuery,
  switchActiveModel,
  updateSessionMeta,
  type DatasourceFreshnessItem,
  type ModelsState,
  type WorkspaceStatus,
} from "./api";
import { AgentTimeline } from "./components/AgentTimeline";
import { AuditLogView } from "./components/AuditLogView";
import { BentoBoard } from "./components/BentoBoard";
import { ChartView } from "./components/ChartView";
import { CommandPalette } from "./components/CommandPalette";
import { EmbedGeneratorView } from "./components/EmbedGeneratorView";
import { EvidenceDrawer } from "./components/EvidenceDrawer";
import { CalibrationQueueView, SemanticEditorView } from "./components/GovernanceViews";
import { HarnessView } from "./components/HarnessView";
import { ModelConfigView } from "./components/ModelConfigView";
import { OnboardingGuide } from "./components/OnboardingGuide";
import { PolicyView } from "./components/PolicyView";
import { QueryPills } from "./components/QueryPills";
import { SessionSidebar } from "./components/SessionSidebar";
import { StudioView } from "./components/StudioView";
import { notifyToast, ToastHost } from "./components/ToastHost";
import { WhyPanel, type WhyPrefill } from "./components/WhyPanel";
import type {
  ClarificationPayload,
  CompiledMeta,
  DocCitation,
  ErrorDetail,
  ProgressStep,
  QueryContract,
  RolePolicyItem,
  SemanticDomainMeta,
  SessionSummaryItem,
  StoredTurnItem,
  TrustedAssetItem,
  TurnItem,
} from "./types";

function storedToTurn(st: StoredTurnItem): TurnItem {
  return {
    id: `hist-${st.id}`,
    question: st.question,
    loading: false,
    steps: [],
    source: st.source,
    summary: st.summary,
    contract: st.contract,
    compiled: st.compiled,
    columns: st.columns,
    rows: st.rows,
    snapshot_hash: st.snapshot_hash,
    doc_citations: [],
    clarification: null,
    timeline: [],
    startedAt: Date.parse(st.created_at) || Date.now(),
  };
}

const DEFAULT_STARTERS = [
  "各大区成交额",
  "按月看成交额和订单量趋势",
  "华东区各渠道成交额",
  "大客户3月和4月的客单价趋势",
];

function buildDynamicStarters(domain: SemanticDomainMeta | null, isDemoWorkspace: boolean): string[] {
  if (!domain || domain.datasets.length === 0) return [];
  if (isDemoWorkspace || domain.domain === "sales" || domain.domain === "sales_demo") {
    return DEFAULT_STARTERS;
  }
  const ds = domain.datasets[0];
  if (!ds || ds.metrics.length === 0) return [];
  const m1 = ds.metrics[0].label || ds.metrics[0].name;
  const m2 = ds.metrics[1]?.label || ds.metrics[1]?.name;
  const dims = ds.dimensions.filter((d) => d.name !== ds.default_time_field);
  const d1 = dims[0]?.aliases[0] || dims[0]?.name;
  const d2 = dims[1]?.aliases[0] || dims[1]?.name;
  const out: string[] = [];
  if (d1) out.push(`各${d1}的${m1}总览`);
  if (ds.default_time_field) out.push(`按月看${m1}趋势`);
  if (d1 && m2) out.push(`按${d1}对比${m1}和${m2}`);
  if (d2) out.push(`各${d2}的${m1}分布`);
  if (out.length === 0) out.push(`统计全量${m1}`);
  return Array.from(new Set(out)).slice(0, 4);
}

function formatDomainDisplay(
  domain: SemanticDomainMeta | null,
  workspaceStatus: WorkspaceStatus | null,
): string {
  if (workspaceStatus?.workspace_mode === "demo") return "销售演示沙箱";
  if (!domain) return "加载中";
  if (domain.datasets.length === 0) return "空白工作区";
  if (domain.domain === "sales" || domain.domain === "sales_demo") return "销售演示沙箱";
  return domain.domain;
}

function errorBadgeText(err?: ErrorDetail | null): string {
  if (!err) return "执行异常 · 诊断";
  if (err.category === "permission_denied") return "权限拦截 · 诊断";
  if (err.category === "network_error") return "网关连接异常 · 诊断";
  if (err.category === "llm_http_error") return "模型接口异常 · 诊断";
  if (err.category === "db_error") return "数据库异常 · 诊断";
  if (err.category === "validation_error") return "契约校验失败 · 诊断";
  return "执行异常 · 诊断";
}

function connectStep(): ProgressStep {
  return {
    key: "connect:1",
    step: "connect",
    label: "已连接事件流，正在准备…",
    detail: "",
    status: "running",
    attempt: 1,
    durationMs: 0,
    startedAt: Date.now(),
  };
}

function localStep(label: string, detail: string, durationMs: number, status: ProgressStep["status"] = "done"): ProgressStep {
  return {
    key: `local:${label}`,
    step: "local",
    label,
    detail,
    status,
    attempt: 1,
    durationMs,
    startedAt: Date.now() - durationMs,
  };
}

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

export function App() {
  const [dark, setDark] = useState(() => {
    const saved = localStorage.getItem("noema_theme");
    if (saved === "dark") return true;
    if (saved === "light") return false;
    return typeof window !== "undefined" && window.matchMedia?.("(prefers-color-scheme: dark)").matches;
  });
  const [tab, setTab] = useState<"ask" | "board" | "why" | "admin">("ask");
  const [adminSubTab, setAdminSubTab] = useState<
    "studio" | "semantic" | "policies" | "models" | "embed" | "calibration" | "audit" | "harness"
  >("studio");
  const [pinnedIds, setPinnedIds] = useState<Record<string, boolean>>({});
  const [sessionId, setSessionId] = useState(
    () => localStorage.getItem("noema_active_session") || `web-${Math.random().toString(36).slice(2, 8)}`,
  );
  const [sessions, setSessions] = useState<SessionSummaryItem[]>([]);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [domain, setDomain] = useState<SemanticDomainMeta | null>(null);
  const [assets, setAssets] = useState<TrustedAssetItem[]>([]);
  const [roles, setRoles] = useState<RolePolicyItem[]>([]);
  const [activeRole, setActiveRole] = useState("ADMIN");
  const [modelsState, setModelsState] = useState<ModelsState>({
    mode: "demo",
    active_model: "RuleBasedDemoLlm",
    models: [],
  });
  const [turns, setTurns] = useState<TurnItem[]>([]);
  const [input, setInput] = useState("");
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [guideOpen, setGuideOpen] = useState(false);
  const [drawerTurnId, setDrawerTurnId] = useState<string | null>(null);
  const [studioMounted, setStudioMounted] = useState(false);
  const [studioBusyLabel, setStudioBusyLabel] = useState<string | null>(null);
  const [freshness, setFreshness] = useState<DatasourceFreshnessItem[]>([]);
  const [workspaceStatus, setWorkspaceStatus] = useState<WorkspaceStatus | null>(null);
  const [workspaceSwitching, setWorkspaceSwitching] = useState(false);
  const [domainSummaryOpen, setDomainSummaryOpen] = useState(false);
  const [whyPrefill, setWhyPrefill] = useState<WhyPrefill | null>(null);
  const [mentionIndex, setMentionIndex] = useState(0);
  const [envMenuOpen, setEnvMenuOpen] = useState(false);
  const [isDesktopWide, setIsDesktopWide] = useState(
    () => typeof window !== "undefined" && window.matchMedia("(min-width: 1280px)").matches,
  );
  const [railOpen, setRailOpen] = useState(() => {
    try {
      return localStorage.getItem("noema_rail_open") !== "false";
    } catch {
      return true;
    }
  });
  const abortRef = useRef<AbortController | null>(null);
  const envMenuRef = useRef<HTMLDivElement | null>(null);
  const askInputRef = useRef<HTMLInputElement | null>(null);

  const loadSessions = () => {
    fetchSessions().then(setSessions).catch(() => { });
  };

  const loadMeta = () => {
    fetchWorkspaceStatus().then(setWorkspaceStatus).catch(() => { });
    fetchDomainMetrics().then(setDomain).catch(() => { });
    fetchDatasourceFreshness().then(setFreshness).catch(() => { });
    fetchTrustedAssets().then(setAssets).catch(() => { });
    fetchModels().then(setModelsState).catch(() => { });
    fetchRoles()
      .then((list) => {
        setRoles(list);
        if (list.length > 0 && !list.some((r) => r.role_id === activeRole)) {
          setActiveRole("ADMIN");
          setActiveUserRole("ADMIN");
        }
      })
      .catch(() => { });
    loadSessions();
  };

  const resetTransientWorkspaceUi = () => {
    abortRef.current?.abort();
    setTurns([]);
    setDrawerTurnId(null);
    setPinnedIds({});
    setDomainSummaryOpen(false);
    setActiveRole("ADMIN");
    setActiveUserRole("ADMIN");
    const nextId = `web-${Math.random().toString(36).slice(2, 8)}`;
    setSessionId(nextId);
    localStorage.setItem("noema_active_session", nextId);
  };

  const handleEnableDemo = async () => {
    setWorkspaceSwitching(true);
    try {
      const status = await enableDemoWorkspace();
      setWorkspaceStatus(status);
      resetTransientWorkspaceUi();
      setTab("ask");
      loadMeta();
      notifyToast({ ok: true, text: "已开启隔离演示沙箱（内置销售样例库），可随时退出。" });
    } catch (err) {
      notifyToast({ ok: false, text: err instanceof Error ? err.message : "启用演示沙箱失败" });
    } finally {
      setWorkspaceSwitching(false);
    }
  };

  const handleDisableDemo = async () => {
    setWorkspaceSwitching(true);
    try {
      const status = await disableDemoWorkspace();
      setWorkspaceStatus(status);
      resetTransientWorkspaceUi();
      loadMeta();
      notifyToast({ ok: true, text: "已退出演示沙箱，回到您的纯净工作区。" });
    } catch (err) {
      notifyToast({ ok: false, text: err instanceof Error ? err.message : "退出演示失败" });
    } finally {
      setWorkspaceSwitching(false);
    }
  };

  const handleResetDemo = async () => {
    setWorkspaceSwitching(true);
    try {
      const status = await resetDemoWorkspace();
      setWorkspaceStatus(status);
      resetTransientWorkspaceUi();
      loadMeta();
      notifyToast({ ok: true, text: "演示沙箱已重置为初始状态。" });
    } catch (err) {
      notifyToast({ ok: false, text: err instanceof Error ? err.message : "重置演示失败" });
    } finally {
      setWorkspaceSwitching(false);
    }
  };

  const handleSelectSession = async (targetId: string) => {
    try {
      const detail = await fetchSessionDetail(targetId);
      setSessionId(targetId);
      localStorage.setItem("noema_active_session", targetId);
      setTurns(detail.turns.map(storedToTurn));
      setTab("ask");
    } catch {
      // keep current session on network error
    }
  };

  const handleNewChat = () => {
    const nextId = `web-${Math.random().toString(36).slice(2, 8)}`;
    setSessionId(nextId);
    localStorage.setItem("noema_active_session", nextId);
    setTurns([]);
    setTab("ask");
  };

  const handleTogglePin = async (id: string, nextPinned: boolean) => {
    await updateSessionMeta(id, { is_pinned: nextPinned }).catch(() => { });
    loadSessions();
  };

  const handleDeleteSession = async (id: string) => {
    await deleteSessionRecord(id).catch(() => { });
    if (id === sessionId) handleNewChat();
    loadSessions();
  };

  const handleRoleSwitch = (roleId: string) => {
    setActiveRole(roleId);
    setActiveUserRole(roleId);
    if (roleId !== "ADMIN" && tab === "admin") {
      setTab("ask");
      notifyToast({ ok: true, text: "已切换至非管理员视角，自动返回问数台。" });
    }
  };

  useEffect(() => {
    localStorage.setItem("noema_active_session", sessionId);
    fetchWorkspaceStatus().then(setWorkspaceStatus).catch(() => { });
    fetchDomainMetrics().then(setDomain).catch(() => { });
    fetchDatasourceFreshness().then(setFreshness).catch(() => { });
    fetchTrustedAssets().then(setAssets).catch(() => { });
    fetchModels().then(setModelsState).catch(() => { });
    fetchRoles().then(setRoles).catch(() => { });
    const savedId = localStorage.getItem("noema_active_session");
    fetchSessions()
      .then((list) => {
        setSessions(list);
        if (savedId && list.some((s) => s.id === savedId)) {
          fetchSessionDetail(savedId)
            .then((detail) => {
              if (detail.turns.length > 0) {
                setTurns(detail.turns.map(storedToTurn));
              }
            })
            .catch(() => { });
        }
      })
      .catch(() => { });
  }, []);

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", dark ? "dark" : "light");
    localStorage.setItem("noema_theme", dark ? "dark" : "light");
  }, [dark]);

  useEffect(() => {
    const mq = window.matchMedia("(min-width: 1280px)");
    const onChange = () => setIsDesktopWide(mq.matches);
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, []);

  useEffect(() => {
    try {
      localStorage.setItem("noema_rail_open", railOpen ? "true" : "false");
    } catch {
      // ignore storage errors
    }
  }, [railOpen]);

  useEffect(() => {
    if (!envMenuOpen) return;
    const onPointer = (e: MouseEvent) => {
      if (envMenuRef.current && !envMenuRef.current.contains(e.target as Node)) {
        setEnvMenuOpen(false);
      }
    };
    window.addEventListener("mousedown", onPointer);
    return () => window.removeEventListener("mousedown", onPointer);
  }, [envMenuOpen]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setPaletteOpen((v) => !v);
      } else if (e.key === "Escape") {
        setPaletteOpen(false);
        setDrawerTurnId(null);
        setHistoryOpen(false);
        setGuideOpen(false);
        setDomainSummaryOpen(false);
        setEnvMenuOpen(false);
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

  useEffect(() => {
    setMentionIndex(0);
  }, [mentionCandidates.length, input]);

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
        steps: [],
        timeline: [connectStep()],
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

    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;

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
            if (eventType === "RUN_FINISHED") {
              return t.loading ? settle(t) : t;
            }
            return t;
          }),
        );
      }, controller.signal);
      loadSessions();
    } catch (err) {
      if (err instanceof Error && err.name === "AbortError") {
        setTurns((prev) =>
          prev.map((t) =>
            t.id === id
              ? {
                ...settle(t),
                source: "clarify",
                summary: "已中止当前提问",
              }
              : t,
          ),
        );
        return;
      }
      setTurns((prev) =>
        prev.map((t) =>
          t.id === id
            ? {
              ...settle(t, true),
              source: "error",
              summary: err instanceof Error ? err.message : "请求失败",
            }
            : t,
        ),
      );
    } finally {
      if (abortRef.current === controller) {
        abortRef.current = null;
      }
    }
  };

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
              error_detail: null,
              timeline: [
                localStep(
                  "免 LLM 确定性重算：编译契约 → 只读查询",
                  `${res.compiled.dialect} · ${res.rows.length} 行`,
                  cost,
                ),
              ],
              totalMs: cost,
              summary: "已通过可编辑查询胶囊确定性重算（0 LLM 耗时）",
            }
            : t,
        ),
      );
    } catch (err) {
      const msg = err instanceof Error ? err.message : "胶囊重算失败";
      setTurns((prev) =>
        prev.map((t) =>
          t.id === turnId ? { ...t, source: "error", summary: msg } : t,
        ),
      );
    }
  };

  const handleDrill = async (turn: TurnItem, mode: "filter" | "breakdown", val: string) => {
    const curDim = turn.contract?.dimensions[0];
    const dims = primaryDataset?.dimensions || [];
    if (!turn.contract || !curDim) {
      await runQuestion(
        mode === "filter" ? `只看${val}` : `只看${val}，进一步拆解子维度`,
      );
      return;
    }

    const curDimMeta = dims.find((d) => d.name === curDim);
    const curDimLabel = curDimMeta?.aliases[0] || curDim;
    const filteredFields = new Set(turn.contract.filters.map((f) => f.field));
    const nextDimMeta =
      mode === "breakdown"
        ? dims.find((d) => d.name !== curDim && !filteredFields.has(d.name) && d.type === "string") ||
        dims.find((d) => d.name !== curDim && !filteredFields.has(d.name)) ||
        dims.find((d) => d.name !== curDim)
        : curDimMeta;

    const nextDims = nextDimMeta ? [nextDimMeta.name] : [];
    const nextFilters = [
      ...turn.contract.filters.filter((f) => f.field !== curDim),
      { field: curDim, op: "eq", value: val },
    ];
    const nextOrder = turn.contract.order_by.filter(
      (o) => turn.contract!.metrics.includes(o.field) || nextDims.includes(o.field),
    );
    const nextContract: QueryContract = {
      ...turn.contract,
      dimensions: nextDims,
      time_grain:
        nextDimMeta && (nextDimMeta.type === "date" || nextDimMeta.type === "datetime")
          ? turn.contract.time_grain || "month"
          : null,
      filters: nextFilters,
      order_by: nextOrder,
    };

    const nextDimLabel = nextDimMeta ? nextDimMeta.aliases[0] || nextDimMeta.name : "明细";
    const drillQuestion =
      mode === "filter"
        ? `只看${curDimLabel}「${val}」`
        : `拆解${curDimLabel}「${val}」的各${nextDimLabel}明细`;
    const id = `t-drill-${Date.now()}`;

    setTurns((prev) => [
      ...prev,
      {
        id,
        question: drillQuestion,
        loading: true,
        steps: [],
        timeline: [connectStep()],
        startedAt: Date.now(),
        source: "governed",
        summary: "",
        contract: nextContract,
        compiled: null,
        columns: [],
        rows: [],
        snapshot_hash: "",
        doc_citations: [],
        clarification: null,
        error_detail: null,
      },
    ]);

    const began = performance.now();
    try {
      const res = await executeContractDirect(nextContract, sessionId);
      const cost = Math.round(performance.now() - began);
      setTurns((prev) =>
        prev.map((t) =>
          t.id === id
            ? {
              ...t,
              loading: false,
              timeline: [
                localStep(
                  "免 LLM 确定性下钻：编译契约 → 只读查询",
                  `${res.compiled.dialect} · ${res.rows.length} 行`,
                  cost,
                ),
              ],
              totalMs: cost,
              source: "governed",
              contract: nextContract,
              compiled: res.compiled,
              columns: res.columns,
              rows: res.rows,
              snapshot_hash: res.snapshot_hash,
              summary:
                mode === "filter"
                  ? `已下钻聚焦 ${curDimLabel}=${val}（免 LLM 秒级直出）`
                  : `已将 ${curDimLabel}=${val} 按「${nextDimLabel}」子维度拆解（免 LLM 秒级直出）`,
            }
            : t,
        ),
      );
    } catch (err) {
      const msg = err instanceof Error ? err.message : "下钻执行失败";
      setTurns((prev) =>
        prev.map((t) =>
          t.id === id ? { ...settle(t, true), source: "error", summary: msg } : t,
        ),
      );
    }
  };

  const activeDrawerTurn = turns.find((t) => t.id === drawerTurnId) || null;
  const primaryDataset = domain?.datasets[0];
  const isDemoWorkspace = workspaceStatus?.workspace_mode === "demo";
  const isWorkspaceEmpty = !domain || domain.datasets.length === 0;
  const starters = buildDynamicStarters(domain, isDemoWorkspace);
  const isAdmin = modelsState.auth_mode === "jwt" || activeRole === "ADMIN";
  const activeRoleObj = roles.find((r) => r.role_id === activeRole);
  const hasRestrictedRole = roles.some((r) => r.role_id === "REGIONAL_ANALYST");
  const roleShortLabel =
    modelsState.auth_mode === "jwt"
      ? "JWT 鉴权"
      : activeRole === "ADMIN"
        ? "管理员"
        : activeRoleObj?.display_name.split("（")[0].split(" (")[0] || activeRole;
  const modelShortLabel =
    modelsState.mode === "llm"
      ? modelsState.active_model
      : isDemoWorkspace
        ? "演示规划器"
        : "未配置模型";
  const totalMetrics = domain?.datasets.reduce((acc, ds) => acc + ds.metrics.length, 0) ?? 0;
  const totalDims = domain?.datasets.reduce((acc, ds) => acc + ds.dimensions.length, 0) ?? 0;
  const latestFreshness = freshness.find((f) => f.latest_ts)?.latest_ts || null;
  const hasDatasource = workspaceStatus ? workspaceStatus.has_datasource : Boolean(modelsState.datasource);
  const hasSemanticModel = workspaceStatus ? workspaceStatus.has_semantic_model : !isWorkspaceEmpty;
  const hasLlm = workspaceStatus ? workspaceStatus.has_llm : modelsState.mode === "llm";
  const isAsking = turns.some((t) => t.loading);
  const useDockedWorkbench = tab === "ask" && isDesktopWide;
  useEffect(() => {
    if (isAdmin && tab === "admin" && adminSubTab === "studio") {
      setStudioMounted(true);
    }
  }, [isAdmin, tab, adminSubTab]);
  const handleGoHome = () => {
    setTab("ask");
    setDrawerTurnId(null);
    setHistoryOpen(false);
    window.scrollTo({ top: 0, behavior: "smooth" });
  };

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="brand">
          <button
            type="button"
            className="icon-btn"
            style={{ height: 28, padding: "0 8px" }}
            onClick={() => {
              loadSessions();
              if (tab === "ask" && isDesktopWide) {
                setRailOpen((v) => !v);
              } else {
                setHistoryOpen(true);
              }
            }}
            title={
              tab === "ask" && isDesktopWide
                ? railOpen
                  ? "收起左侧工作台栏"
                  : "展开左侧工作台栏"
                : "历史对话与收藏夹"
            }
            aria-label="切换工作台侧栏或历史对话"
          >
            <PanelLeft size={13} /> 历史
          </button>
          <button
            type="button"
            className="brand-title"
            title="返回问数台首页"
            onClick={handleGoHome}
            style={{ display: "inline-flex", alignItems: "center", gap: 7 }}
          >
            <span className="brand-mark" aria-hidden="true">N</span>
            Noema
          </button>
          {isAdmin ? (
            <button
              type="button"
              className="brand-sub"
              title={`点击前往数据接入与建模 · ${domain?.domain || "workspace"}${modelsState.datasource ? ` · ${modelsState.datasource}` : ""}`}
              onClick={() => {
                setTab("admin");
                setAdminSubTab("studio");
              }}
            >
              格物问数 · {formatDomainDisplay(domain, workspaceStatus)}
            </button>
          ) : (
            <span
              className="brand-sub"
              title={`格物问数 · ${formatDomainDisplay(domain, workspaceStatus)}${modelsState.datasource ? ` · ${modelsState.datasource}` : ""}`}
            >
              格物问数 · {formatDomainDisplay(domain, workspaceStatus)}
            </span>
          )}
        </div>

        <nav className="nav-tabs">
          <button className={`nav-tab ${tab === "ask" ? "active" : ""}`} onClick={() => setTab("ask")}>
            问数台
          </button>
          <button className={`nav-tab ${tab === "board" ? "active" : ""}`} onClick={() => setTab("board")}>
            活看板
          </button>
          <button className={`nav-tab ${tab === "why" ? "active" : ""}`} onClick={() => setTab("why")}>
            根因调查
          </button>
          {isAdmin && (
            <button
              className={`nav-tab ${tab === "admin" ? "active" : ""}`}
              onClick={() => setTab("admin")}
            >
              治理台
              {studioBusyLabel && (
                <span style={{ marginLeft: 4, fontSize: 12, color: "var(--governed)" }}>
                  · {studioBusyLabel}
                </span>
              )}
            </button>
          )}
        </nav>

        <div className="topbar-actions">
          <button
            type="button"
            className="icon-btn"
            onClick={() => setPaletteOpen(true)}
            title="认证资产与快捷指令 (⌘K)"
            aria-label="打开认证资产与快捷指令"
          >
            <Command size={13} /> K
          </button>

          <div className="env-menu-wrap" ref={envMenuRef}>
            <button
              type="button"
              className={`env-menu-trigger ${modelsState.auth_mode !== "jwt" && activeRole !== "ADMIN" ? "restricted" : ""}`}
              aria-expanded={envMenuOpen}
              aria-haspopup="dialog"
              onClick={() => setEnvMenuOpen((v) => !v)}
              title="切换角色视角、大模型或新手引导"
            >
              <SlidersHorizontal size={13} />
              <span>
                {roleShortLabel} · {modelShortLabel}
              </span>
              <ChevronDown size={12} />
            </button>

            {envMenuOpen && (
              <div className="env-popover" role="dialog" aria-label="工作区视角与模型配置">
                {modelsState.auth_mode === "jwt" ? (
                  <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", fontSize: 12.5 }}>
                    <span style={{ color: "var(--text-muted)" }}>身份鉴权</span>
                    <span className="badge governed" style={{ cursor: "default" }}>
                      <ShieldCheck size={12} /> JWT 鉴权生效
                    </span>
                  </div>
                ) : (
                  roles.length > 0 && (
                    <label className="studio-field">
                      <span>问数角色视角（验证行权限与脱敏）</span>
                      <select
                        id="role-switcher"
                        name="role_switcher"
                        value={activeRole}
                        onChange={(e) => {
                          if (e.target.value === "__MANAGE_ROLES__") {
                            setTab("admin");
                            setAdminSubTab("policies");
                            setEnvMenuOpen(false);
                            return;
                          }
                          handleRoleSwitch(e.target.value);
                          setEnvMenuOpen(false);
                        }}
                      >
                        {roles.map((r) => (
                          <option key={r.role_id} value={r.role_id}>
                            {r.display_name}
                          </option>
                        ))}
                        {isAdmin && <option value="__MANAGE_ROLES__">＋ 自定义 / 管理视角…</option>}
                      </select>
                    </label>
                  )
                )}

                {modelsState.mode === "llm" && modelsState.models.length > 0 ? (
                  <label className="studio-field">
                    <span>推理大模型</span>
                    <select
                      id="model-switcher"
                      name="model_switcher"
                      value={modelsState.active_model}
                      onChange={(e) => {
                        if (e.target.value === "__MANAGE_MODELS__") {
                          setTab("admin");
                          setAdminSubTab("models");
                          setEnvMenuOpen(false);
                          return;
                        }
                        switchActiveModel(e.target.value)
                          .then((next) => setModelsState(next))
                          .catch(() => { });
                        setEnvMenuOpen(false);
                      }}
                    >
                      {modelsState.models.map((m) => (
                        <option key={m} value={m}>
                          {m}
                        </option>
                      ))}
                      {isAdmin && <option value="__MANAGE_MODELS__">＋ 配置 / 追加模型…</option>}
                    </select>
                  </label>
                ) : (
                  <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                    <span style={{ fontSize: 12, color: "var(--text-muted)" }}>
                      {isDemoWorkspace
                        ? "当前运行于内置「演示规划器」（仅支持演示沙箱）"
                        : "当前尚未配置推理大模型，接入自有库前请先配置。"}
                    </span>
                    {isAdmin && (
                      <button
                        type="button"
                        className="icon-btn"
                        style={{ justifyContent: "center" }}
                        onClick={() => {
                          setTab("admin");
                          setAdminSubTab("models");
                          setEnvMenuOpen(false);
                        }}
                      >
                        去配置大模型接入…
                      </button>
                    )}
                  </div>
                )}

                <div style={{ paddingTop: 10, borderTop: "1px solid var(--border)", display: "flex", flexDirection: "column", gap: 6 }}>
                  <button
                    type="button"
                    className="icon-btn"
                    style={{
                      justifyContent: "center",
                      borderColor: isDemoWorkspace ? "var(--accent)" : "var(--governed)",
                      color: isDemoWorkspace ? "var(--accent)" : "var(--governed)",
                    }}
                    disabled={workspaceSwitching}
                    onClick={() => {
                      setEnvMenuOpen(false);
                      if (isDemoWorkspace) {
                        handleDisableDemo();
                      } else {
                        handleEnableDemo();
                      }
                    }}
                  >
                    <Play size={12} />
                    {isDemoWorkspace ? "退出演示，回到我的工作区" : "一键试用演示沙箱"}
                  </button>
                  <button
                    type="button"
                    className="icon-btn"
                    style={{
                      justifyContent: "center",
                      borderColor: guideOpen ? "var(--governed)" : undefined,
                      color: guideOpen ? "var(--governed)" : undefined,
                    }}
                    onClick={() => {
                      setGuideOpen((v) => !v);
                      setEnvMenuOpen(false);
                    }}
                  >
                    <HelpCircle size={13} />
                    {guideOpen ? "收起上手引导" : "3 分钟上手引导"}
                  </button>
                </div>
              </div>
            )}
          </div>

          <button type="button" className="icon-btn" onClick={() => setDark((d) => !d)} aria-label="切换主题">
            {dark ? <Sun size={13} /> : <Moon size={13} />}
          </button>
        </div>
      </header>

      {isDemoWorkspace && (
        <div className="demo-sandbox-banner" role="status">
          <span>
            当前处于<strong>隔离演示沙箱</strong>（内置销售样例库，不影响您的真实工作区与数据库配置）
          </span>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <button
              type="button"
              className="icon-btn"
              disabled={workspaceSwitching}
              onClick={handleResetDemo}
            >
              <RotateCcw size={12} /> 重置演示数据
            </button>
            <button
              type="button"
              className="icon-btn"
              disabled={workspaceSwitching}
              onClick={handleDisableDemo}
            >
              退出演示，回到我的工作区
            </button>
          </div>
        </div>
      )}

      {modelsState.auth_mode !== "jwt" && activeRole !== "ADMIN" && (
        <div className="role-posture-banner" role="status">
          <span>
            当前处于「<strong>{activeRoleObj?.display_name || activeRole}</strong>」视角——行级权限与列脱敏策略实时生效中，治理台已隐藏。
          </span>
          <button type="button" className="icon-btn" onClick={() => handleRoleSwitch("ADMIN")}>
            <RotateCcw size={12} /> 恢复管理员视角
          </button>
        </div>
      )}

      {(() => {
        const guideNode = (
          <OnboardingGuide
            open={guideOpen}
            isAdmin={isAdmin}
            activeRole={activeRole}
            authMode={modelsState.auth_mode}
            hasRestrictedRole={hasRestrictedRole}
            isDemoWorkspace={isDemoWorkspace}
            isWorkspaceEmpty={isWorkspaceEmpty}
            sampleQuestion={starters[0] || "各大区成交额"}
            onClose={() => setGuideOpen(false)}
            onTryAsk={(q) => {
              setTab("ask");
              runQuestion(q);
            }}
            onEnableDemo={handleEnableDemo}
            onOpenBoard={() => setTab("board")}
            onOpenAdmin={(sub) => {
              setTab("admin");
              setAdminSubTab(sub);
            }}
            onSwitchRole={handleRoleSwitch}
          />
        );

        const askBodyNode = (
          <>
            {!isDemoWorkspace && !isWorkspaceEmpty && modelsState.mode !== "llm" && (
              <div className="status-banner err" style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: 8 }}>
                <span>
                  当前尚未配置推理大模型，自有数据库无法生成自然语言查询计划。请先前往「治理台 → 模型配置」接入 OpenAI 兼容模型。
                </span>
                {isAdmin && (
                  <button
                    type="button"
                    className="icon-btn"
                    onClick={() => {
                      setTab("admin");
                      setAdminSubTab("models");
                    }}
                  >
                    去配置大模型
                  </button>
                )}
              </div>
            )}

            {turns.length === 0 && isWorkspaceEmpty && (
              <section className="hero-empty">
                <h1>言必有据，问数求真</h1>
                <p>
                  当前工作区干净无预设假数据。只需 3 步接入您的数据库与大模型即可开始可信问数，也可一键开启隔离演示沙箱先体验全流程。
                </p>

                <div className="setup-checklist">
                  <div className={`setup-step-card ${hasLlm ? "ready" : ""}`}>
                    <div>
                      <div className="setup-step-head">
                        <strong style={{ fontSize: 13.5 }}>1. 配置推理大模型</strong>
                        {hasLlm ? (
                          <span className="badge governed" style={{ cursor: "default" }}>
                            <CheckCircle2 size={12} /> 已就绪
                          </span>
                        ) : (
                          <span className="badge exploratory" style={{ cursor: "default" }}>
                            待配置
                          </span>
                        )}
                      </div>
                      <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 6, lineHeight: 1.55 }}>
                        {hasLlm
                          ? `当前活跃模型：${modelsState.active_model}`
                          : "支持 DeepSeek、通义千问、OpenAI、Ollama 等任何兼容接口。"}
                      </div>
                    </div>
                    {isAdmin && (
                      <button
                        type="button"
                        className="icon-btn"
                        onClick={() => {
                          setTab("admin");
                          setAdminSubTab("models");
                        }}
                      >
                        {hasLlm ? "管理模型配置" : "去配置大模型"}
                      </button>
                    )}
                  </div>

                  <div className={`setup-step-card ${hasDatasource ? "ready" : ""}`}>
                    <div>
                      <div className="setup-step-head">
                        <strong style={{ fontSize: 13.5 }}>2. 连接只读数据库</strong>
                        {hasDatasource ? (
                          <span className="badge governed" style={{ cursor: "default" }}>
                            <CheckCircle2 size={12} /> 已连接
                          </span>
                        ) : (
                          <span className="badge exploratory" style={{ cursor: "default" }}>
                            未连接
                          </span>
                        )}
                      </div>
                      <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 6, lineHeight: 1.55 }}>
                        {hasDatasource
                          ? `当前数据源：${workspaceStatus?.datasource || modelsState.datasource}`
                          : "支持 MySQL、PostgreSQL 及达梦/金仓/Doris（JDBC Sidecar）。"}
                      </div>
                    </div>
                    {isAdmin && (
                      <button
                        type="button"
                        className="icon-btn"
                        onClick={() => {
                          setTab("admin");
                          setAdminSubTab("studio");
                        }}
                      >
                        {hasDatasource ? "调整接入表" : "去连接数据库"}
                      </button>
                    )}
                  </div>

                  <div className={`setup-step-card ${hasSemanticModel ? "ready" : ""}`}>
                    <div>
                      <div className="setup-step-head">
                        <strong style={{ fontSize: 13.5 }}>3. AI 建模与发布</strong>
                        {hasSemanticModel ? (
                          <span className="badge governed" style={{ cursor: "default" }}>
                            <CheckCircle2 size={12} /> 已发布
                          </span>
                        ) : (
                          <span className="badge exploratory" style={{ cursor: "default" }}>
                            待建模
                          </span>
                        )}
                      </div>
                      <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 6, lineHeight: 1.55 }}>
                        选中业务表并可选上传口径文档，一键生成受控语义模型并热发布。
                      </div>
                    </div>
                    {isAdmin && (
                      <button
                        type="button"
                        className="icon-btn"
                        onClick={() => {
                          setTab("admin");
                          setAdminSubTab("studio");
                        }}
                      >
                        去生成语义模型
                      </button>
                    )}
                  </div>
                </div>

                <div style={{ marginTop: 20, display: "flex", justifyContent: "center", gap: 10, flexWrap: "wrap" }}>
                  {isAdmin && (
                    <button
                      type="button"
                      className="send-btn"
                      style={{ padding: "8px 16px", fontSize: 13 }}
                      onClick={() => {
                        setTab("admin");
                        setAdminSubTab("studio");
                      }}
                    >
                      <Database size={13} style={{ marginRight: 6, verticalAlign: "-2px" }} />
                      接入我的数据库与模型
                    </button>
                  )}
                  <button
                    type="button"
                    className="icon-btn"
                    disabled={workspaceSwitching}
                    style={{
                      padding: "8px 15px",
                      borderColor: "var(--governed)",
                      color: "var(--governed)",
                      fontWeight: 600,
                    }}
                    onClick={handleEnableDemo}
                  >
                    <Play size={13} /> {workspaceSwitching ? "正在开启演示…" : "一键试用演示沙箱"}
                  </button>
                  {!guideOpen && (
                    <button
                      type="button"
                      className="icon-btn"
                      style={{ padding: "8px 14px" }}
                      onClick={() => setGuideOpen(true)}
                    >
                      <Compass size={13} /> 3 分钟上手引导
                    </button>
                  )}
                </div>
              </section>
            )}

            {turns.length === 0 && !isWorkspaceEmpty && (
              <section className="hero-empty">
                <h1>言必有据，问数求真</h1>
                <p>
                  像问同事一样用中文提问——出图后点击柱子即可继续下钻，输入 <kbd>@</kbd> 自动联想指标，按{" "}
                  <kbd>⌘K</kbd> 秒出常用报表。
                </p>
                <div className="workspace-posture-bar">
                  <span>
                    语义域：<strong style={{ color: "var(--text)" }}>{formatDomainDisplay(domain, workspaceStatus)}</strong>
                  </span>
                  <button
                    type="button"
                    className="posture-metric-btn"
                    aria-expanded={domainSummaryOpen}
                    onClick={() => setDomainSummaryOpen((v) => !v)}
                  >
                    已治理 {totalMetrics} 个指标 / {totalDims} 个维度
                  </button>
                  {latestFreshness && (
                    <span>
                      数据更新至 <span className="mono" style={{ color: "var(--text)" }}>{latestFreshness.slice(0, 16)}</span>
                    </span>
                  )}
                  <span>
                    当前视角：<strong style={{ color: "var(--text)" }}>{activeRoleObj?.display_name || activeRole}</strong>
                  </span>
                </div>
                {domainSummaryOpen && domain && (
                  <div className="domain-glossary-popover">
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
                      <strong style={{ fontSize: 13 }}>当前域已治理指标与维度清单</strong>
                      <button type="button" className="icon-btn" onClick={() => setDomainSummaryOpen(false)}>
                        收起
                      </button>
                    </div>
                    <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                      {domain.datasets.map((ds) => (
                        <div key={ds.name} style={{ fontSize: 12.5 }}>
                          <div style={{ fontWeight: 600, marginBottom: 4 }}>
                            数据集 <span className="mono">{ds.name}</span>（表 <span className="mono">{ds.table}</span>）
                          </div>
                          <div style={{ color: "var(--text-muted)", lineHeight: 1.6 }}>
                            指标：{ds.metrics.map((m) => `${m.label}(${m.name})`).join("、") || "无"}
                          </div>
                          <div style={{ color: "var(--text-muted)", lineHeight: 1.6 }}>
                            维度：{ds.dimensions.map((d) => `${d.aliases[0] || d.name}(${d.name})`).join("、") || "无"}
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
                <div className="starter-grid">
                  {starters.map((q) => (
                    <button key={q} className="starter-chip" onClick={() => runQuestion(q)}>
                      {q}
                    </button>
                  ))}
                </div>
                {(isAdmin || !guideOpen) && (
                  <div style={{ marginTop: 18, display: "flex", justifyContent: "center", gap: 10, flexWrap: "wrap" }}>
                    {isAdmin && (
                      <button
                        className="icon-btn"
                        style={{ padding: "8px 16px", fontSize: 13 }}
                        onClick={() => {
                          setTab("admin");
                          setAdminSubTab("studio");
                        }}
                      >
                        <Database size={13} style={{ marginRight: 6, verticalAlign: "-2px" }} />
                        接入我的数据库与表
                      </button>
                    )}
                    {!guideOpen && (
                      <button
                        className="icon-btn"
                        style={{
                          padding: "8px 14px",
                          borderColor: "var(--governed)",
                          color: "var(--governed)",
                          fontWeight: 600,
                        }}
                        onClick={() => setGuideOpen(true)}
                      >
                        <Compass size={13} /> 3 分钟互动上手引导
                      </button>
                    )}
                  </div>
                )}
              </section>
            )}

            {turns.some((t) => !t.loading && t.columns.length > 0) && (
              <div
                style={{
                  display: "flex",
                  justifyContent: "space-between",
                  alignItems: "center",
                  marginBottom: 12,
                  fontSize: 12,
                  color: "var(--text-muted)",
                }}
              >
                <span>当前会话共 {turns.length} 轮对话</span>
                <button
                  className="icon-btn"
                  onClick={() => {
                    const sections = turns
                      .filter((t) => !t.loading && t.columns.length > 0)
                      .map((t, idx) => {
                        const hdr = `| ${t.columns.join(" | ")} |`;
                        const sep = `| ${t.columns.map(() => "---").join(" | ")} |`;
                        const body = t.rows
                          .slice(0, 50)
                          .map((r) => `| ${t.columns.map((c) => String(r[c] ?? "")).join(" | ")} |`)
                          .join("\n");
                        const truncNote =
                          t.rows.length > 50
                            ? `\n\n> 注：共 ${t.rows.length} 行，简报仅展示前 50 行，完整数据请导出 Excel。`
                            : "";
                        const sqlBlock = t.compiled?.sql ? `\n\`\`\`sql\n${t.compiled.sql}\n\`\`\`\n` : "";
                        return `## ${idx + 1}. ${t.question}\n\n- 口径轨道：${t.source}\n- 摘要：${t.summary || "-"}\n- 快照 Hash：\`${t.snapshot_hash || "-"}\`\n\n${hdr}\n${sep}\n${body}${truncNote}\n${sqlBlock}`;
                      });
                    const md = `# Noema 问数分析简报 (${domain?.domain || "report"})\n\n导出时间：${new Date().toISOString()}\n\n${sections.join("\n---\n\n")}`;
                    const blob = new Blob([md], { type: "text/markdown;charset=utf-8" });
                    const url = URL.createObjectURL(blob);
                    const a = document.createElement("a");
                    a.href = url;
                    a.download = `noema_brief_${sessionId}.md`;
                    a.click();
                    URL.revokeObjectURL(url);
                  }}
                >
                  <FileText size={12} /> 导出分析简报 (.md)
                </button>
              </div>
            )}

            {turns.map((turn) => {
              const drawerActive = drawerTurnId === turn.id;
              return (
                <article key={turn.id} className="turn-card">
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
                            disabled={Boolean(pinnedIds[turn.id])}
                            onClick={() => {
                              if (!turn.contract) return;
                              pinBoardCard(turn.question, turn.contract)
                                .then(() => {
                                  setPinnedIds((p) => ({ ...p, [turn.id]: true }));
                                  notifyToast({
                                    ok: true,
                                    text: "已将该分析卡片固定到「活看板」，支持自动刷新与巡检。",
                                    actionLabel: "去活看板查看 →",
                                    onAction: () => setTab("board"),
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
                            <Pin size={12} /> {pinnedIds[turn.id] ? "已固定" : "Pin 到活看板"}
                          </button>
                        )}
                        <button
                          className={`badge ${turn.source}`}
                          aria-expanded={drawerActive}
                          style={drawerActive ? { boxShadow: "0 0 0 2px color-mix(in srgb, var(--governed) 35%, transparent)" } : undefined}
                          onClick={() =>
                            (turn.compiled || turn.error_detail) &&
                            setDrawerTurnId((cur) => (cur === turn.id ? null : turn.id))
                          }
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
                            onClick={() => runQuestion(`${turn.question}（${opt.label}）`)}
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
                      <div
                        style={{
                          display: "flex",
                          alignItems: "center",
                          flexWrap: "wrap",
                          gap: 8,
                          marginTop: 10,
                        }}
                      >
                        {turn.error_detail && (
                          <>
                            <span className="mono" style={{ fontSize: 12, color: "var(--text-muted)" }}>
                              Trace: {turn.error_detail.trace_id}
                            </span>
                            <button className="icon-btn" onClick={() => setDrawerTurnId(turn.id)}>
                              查看完整诊断
                            </button>
                          </>
                        )}
                        <button className="icon-btn" onClick={() => runQuestion(turn.question)}>
                          <RotateCcw size={12} /> 重试提问
                        </button>
                      </div>
                    </div>
                  ) : (
                    !turn.loading &&
                    turn.summary && <div className="turn-insight-callout">{turn.summary}</div>
                  )}

                  {!turn.loading && turn.contract && primaryDataset && (
                    <QueryPills
                      contract={turn.contract}
                      dataset={primaryDataset}
                      onChange={(next) => handlePillChange(turn.id, next)}
                    />
                  )}

                  {!turn.loading && turn.columns.length > 0 && (
                    <ChartView
                      columns={turn.columns}
                      rows={turn.rows}
                      dark={dark}
                      dataset={primaryDataset}
                      question={turn.question}
                      onDrill={(mode, val) => handleDrill(turn, mode, val)}
                    />
                  )}

                  {!turn.loading && turn.suggestions && turn.suggestions.length > 0 && (
                    <div className="turn-followups">
                      <span className="turn-followups-label">继续追问</span>
                      {turn.suggestions.map((q) => (
                        <button key={q} className="followup-chip" onClick={() => runQuestion(q)}>
                          {q}
                        </button>
                      ))}
                    </div>
                  )}
                </article>
              );
            })}
          </>
        );

        const composerNode = (
          <div className={`composer-dock ${useDockedWorkbench ? "in-workbench" : ""}`}>
            <div className="composer-wrap">
              {mentionCandidates.length > 0 && (
                <div className="mention-menu" role="listbox" aria-label="治理指标与维度联想">
                  {mentionCandidates.map((item, idx) => (
                    <button
                      key={item.key}
                      type="button"
                      role="option"
                      aria-selected={idx === mentionIndex}
                      className={`mention-item ${idx === mentionIndex ? "selected" : ""}`}
                      onMouseEnter={() => setMentionIndex(idx)}
                      onClick={() => {
                        const atIdx = input.lastIndexOf("@");
                        setInput(`${input.slice(0, atIdx)}${item.label} `);
                      }}
                    >
                      <span>{item.label}</span>
                      <span className="mono" style={{ fontSize: 12, color: "var(--text-muted)" }}>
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
                  ref={askInputRef}
                  id="ask-input"
                  name="ask_input"
                  value={input}
                  disabled={isWorkspaceEmpty}
                  onChange={(e) => setInput(e.target.value)}
                  onKeyDown={(e) => {
                    if (mentionCandidates.length === 0) return;
                    if (e.key === "ArrowDown") {
                      e.preventDefault();
                      setMentionIndex((i) => (i + 1) % mentionCandidates.length);
                    } else if (e.key === "ArrowUp") {
                      e.preventDefault();
                      setMentionIndex((i) => (i - 1 + mentionCandidates.length) % mentionCandidates.length);
                    } else if (e.key === "Enter" || e.key === "Tab") {
                      e.preventDefault();
                      const picked = mentionCandidates[mentionIndex] || mentionCandidates[0];
                      if (picked) {
                        const atIdx = input.lastIndexOf("@");
                        setInput(`${input.slice(0, atIdx)}${picked.label} `);
                      }
                    } else if (e.key === "Escape") {
                      e.preventDefault();
                      const atIdx = input.lastIndexOf("@");
                      if (atIdx !== -1) {
                        setInput(input.slice(0, atIdx));
                      }
                    }
                  }}
                  placeholder={
                    isWorkspaceEmpty
                      ? "请先接入数据库并发布语义模型，或点击上方「一键试用演示沙箱」体验…"
                      : "输入业务问题（支持追问，输入 @ 联想治理指标，⌘K 唤起认证资产）…"
                  }
                />
                {isAsking && (
                  <button
                    type="button"
                    className="icon-btn danger"
                    onClick={() => abortRef.current?.abort()}
                  >
                    <Square size={12} /> 停止
                  </button>
                )}
                <button className="send-btn" type="submit" disabled={isWorkspaceEmpty || !input.trim() || isAsking}>
                  提问
                </button>
              </form>
            </div>
          </div>
        );

        if (useDockedWorkbench) {
          return (
            <div className={`ask-workbench ${railOpen ? "has-rail" : ""} ${activeDrawerTurn ? "has-inspector" : ""}`}>
              <SessionSidebar
                open={railOpen}
                variant="docked"
                sessions={sessions}
                activeSessionId={sessionId}
                domain={domain}
                onClose={() => setRailOpen(false)}
                onNewChat={handleNewChat}
                onSelectSession={handleSelectSession}
                onTogglePin={handleTogglePin}
                onDeleteSession={handleDeleteSession}
                onInsertTerm={(term) => {
                  setInput((prev) => `${prev ? `${prev} ` : ""}${term} `);
                  askInputRef.current?.focus();
                }}
              />
              <div className="workbench-center">
                <main className="main-container workbench-main">
                  {guideNode}
                  {askBodyNode}
                </main>
                {composerNode}
              </div>
              <EvidenceDrawer
                variant="docked"
                turn={activeDrawerTurn}
                sessionId={sessionId}
                onClose={() => setDrawerTurnId(null)}
                onFeedbackSaved={() =>
                  notifyToast({ ok: true, text: "已提交口径反馈至「校准队列」，审批后可沉淀为黄金示例。" })
                }
              />
            </div>
          );
        }

        return (
          <>
            <main className={`main-container ${tab === "admin" && isAdmin ? "wide" : ""}`}>
              {guideNode}
              {tab === "board" && (
                <BentoBoard
                  dataset={primaryDataset}
                  dark={dark}
                  latestTs={latestFreshness}
                  isDemoWorkspace={isDemoWorkspace}
                  onGoStudio={() => {
                    setTab("admin");
                    setAdminSubTab("studio");
                  }}
                  onEnableDemo={handleEnableDemo}
                  onJumpToWhy={(prefill) => {
                    if (prefill) setWhyPrefill({ ...prefill, seq: Date.now() });
                    setTab("why");
                  }}
                />
              )}
              {tab === "why" && (
                <WhyPanel
                  dataset={primaryDataset}
                  prefill={whyPrefill}
                  latestTs={latestFreshness}
                  isDemoWorkspace={isDemoWorkspace}
                  onGoStudio={() => {
                    setTab("admin");
                    setAdminSubTab("studio");
                  }}
                  onEnableDemo={handleEnableDemo}
                />
              )}
              {isAdmin && (
                <div style={{ display: tab === "admin" ? "block" : "none" }}>
                  <div className="admin-workspace">
                    <aside className="admin-sidebar" aria-label="数据治理导航">
                      {(
                        [
                          {
                            group: "数据与语义",
                            items: [
                              ["studio", "数据接入"],
                              ["semantic", "语义建模"],
                            ],
                          },
                          {
                            group: "安全与分发",
                            items: [
                              ["policies", "权限中心"],
                              ["embed", "嵌入分发"],
                              ["models", "模型配置"],
                            ],
                          },
                          {
                            group: "质量与合规",
                            items: [
                              ["calibration", "校准队列"],
                              ["audit", "审计报表"],
                              ["harness", "评测门禁"],
                            ],
                          },
                        ] as const
                      ).map(({ group, items }) => (
                        <div key={group} className="admin-group">
                          <div className="admin-group-title">{group}</div>
                          {items.map(([key, label]) => (
                            <button
                              key={key}
                              type="button"
                              className={`admin-nav-btn ${adminSubTab === key ? "active" : ""}`}
                              onClick={() => setAdminSubTab(key)}
                            >
                              <span>{label}</span>
                              {key === "studio" && studioBusyLabel && (
                                <span className="badge governed" style={{ fontSize: 12, padding: "1px 6px" }}>
                                  {studioBusyLabel}
                                </span>
                              )}
                            </button>
                          ))}
                        </div>
                      ))}
                    </aside>

                    <div className="admin-main">
                      {studioMounted && (
                        <div style={{ display: adminSubTab === "studio" ? "block" : "none" }}>
                          <StudioView
                            isDemoWorkspace={isDemoWorkspace}
                            onPublished={loadMeta}
                            onGoAsk={() => setTab("ask")}
                            onGoPolicies={() => setAdminSubTab("policies")}
                            onBusyChange={setStudioBusyLabel}
                          />
                        </div>
                      )}
                      {tab === "admin" && adminSubTab === "semantic" && <SemanticEditorView onDomainUpdated={loadMeta} />}
                      {tab === "admin" && adminSubTab === "policies" && (
                        <PolicyView
                          dataset={primaryDataset}
                          activeRole={activeRole}
                          onSelectRole={handleRoleSwitch}
                          onRolesChanged={loadMeta}
                          onJumpToAsk={() => setTab("ask")}
                        />
                      )}
                      {tab === "admin" && adminSubTab === "models" && (
                        <ModelConfigView onModelsUpdated={loadMeta} />
                      )}
                      {tab === "admin" && adminSubTab === "embed" && <EmbedGeneratorView />}
                      {tab === "admin" && adminSubTab === "calibration" && <CalibrationQueueView />}
                      {tab === "admin" && adminSubTab === "audit" && <AuditLogView />}
                      {tab === "admin" && adminSubTab === "harness" && <HarnessView />}
                    </div>
                  </div>
                </div>
              )}
              {tab === "ask" && askBodyNode}
            </main>
            {tab === "ask" && composerNode}
            <EvidenceDrawer
              variant="overlay"
              turn={activeDrawerTurn}
              sessionId={sessionId}
              onClose={() => setDrawerTurnId(null)}
              onFeedbackSaved={() =>
                notifyToast({ ok: true, text: "已提交口径反馈至「校准队列」，审批后可沉淀为黄金示例。" })
              }
            />
          </>
        );
      })()}

      <CommandPalette
        open={paletteOpen}
        assets={assets}
        isAdmin={isAdmin}
        onClose={() => setPaletteOpen(false)}
        onRunQuestion={runQuestion}
        onSwitchTab={(next, adminSub) => {
          if (next === "admin") {
            setTab("admin");
            if (adminSub) setAdminSubTab(adminSub);
          } else {
            setTab(next);
          }
        }}
        onToggleTheme={() => setDark((d) => !d)}
      />

      <SessionSidebar
        open={historyOpen}
        variant="overlay"
        sessions={sessions}
        activeSessionId={sessionId}
        domain={domain}
        onClose={() => setHistoryOpen(false)}
        onNewChat={handleNewChat}
        onSelectSession={handleSelectSession}
        onTogglePin={handleTogglePin}
        onDeleteSession={handleDeleteSession}
      />

      <ToastHost />
    </div>
  );
}
