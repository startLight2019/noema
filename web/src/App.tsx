import { lazy, Suspense, useEffect, useMemo, useRef, useState } from "react";
import { FileText, RotateCcw, Square } from "lucide-react";
import {
  clearAuthTokens,
  deleteSessionRecord,
  disableDemoWorkspace,
  enableDemoWorkspace,
  executeContractDirect,
  fetchAuthMe,
  fetchDatasourceFreshness,
  fetchDomainMetrics,
  fetchHealth,
  fetchModels,
  fetchRoles,
  fetchSessionDetail,
  fetchSessions,
  fetchTrustedAssets,
  fetchWorkspaceStatus,
  getAccessToken,
  resetDemoWorkspace,
  setActiveUserRole,
  streamNaturalQuery,
  updateSessionMeta,
  type AuthUserInfo,
  type DatasourceFreshnessItem,
  type ModelsState,
  type WorkspaceStatus,
} from "./api";
import { AdminWorkspace } from "./components/AdminWorkspace";
import { CleanWelcomeHero } from "./components/CleanWelcomeHero";
import { CommandPalette, type AdminSubTabKey, type MainTabKey } from "./components/CommandPalette";
import { EvidenceDrawer } from "./components/EvidenceDrawer";
import { JwtAuthGate } from "./components/JwtAuthGate";
import { OnboardingGuide } from "./components/OnboardingGuide";
import { SessionSidebar } from "./components/SessionSidebar";
import { notifyToast, ToastHost } from "./components/ToastHost";
import { Topbar } from "./components/Topbar";
import { TurnCard } from "./components/TurnCard";
import type { WhyPrefill } from "./components/WhyPanel";
import type {
  ClarificationPayload,
  CompiledMeta,
  DocCitation,
  ErrorDetail,
  QueryContract,
  RolePolicyItem,
  SemanticDomainMeta,
  SessionSummaryItem,
  TrustedAssetItem,
  TurnItem,
} from "./types";
import {
  buildDynamicStarters,
  buildMarkdownBrief,
  connectStep,
  filterMentionCandidates,
  localStep,
  settleTurn,
  storedToTurn,
  upsertStep,
} from "./utils/workbench";

const LazyBentoBoard = lazy(() =>
  import("./components/BentoBoard").then((m) => ({ default: m.BentoBoard })),
);
const LazyWhyPanel = lazy(() =>
  import("./components/WhyPanel").then((m) => ({ default: m.WhyPanel })),
);

export function App() {
  const [dark, setDark] = useState(() => {
    const saved = localStorage.getItem("noema_theme");
    if (saved === "dark") return true;
    if (saved === "light") return false;
    return typeof window !== "undefined" && window.matchMedia?.("(prefers-color-scheme: dark)").matches;
  });
  const [authMode, setAuthMode] = useState<"dev" | "jwt" | "oidc">("dev");
  const [authChecked, setAuthChecked] = useState(false);
  const [authUser, setAuthUser] = useState<AuthUserInfo | null>(null);
  const [authNotice, setAuthNotice] = useState("");
  const [tab, setTab] = useState<MainTabKey>("ask");
  const [adminSubTab, setAdminSubTab] = useState<AdminSubTabKey>("studio");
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

  const loadSessions = (restoreSaved = false) => {
    const savedId = restoreSaved ? localStorage.getItem("noema_active_session") : null;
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
            .catch(() => {});
        }
      })
      .catch(() => {});
  };

  const loadMeta = (restoreSaved = false) => {
    fetchWorkspaceStatus().then(setWorkspaceStatus).catch(() => {});
    fetchDomainMetrics().then(setDomain).catch(() => {});
    fetchDatasourceFreshness().then(setFreshness).catch(() => {});
    fetchTrustedAssets().then(setAssets).catch(() => {});
    fetchModels().then(setModelsState).catch(() => {});
    fetchRoles()
      .then((list) => {
        setRoles(list);
        if (list.length > 0 && !list.some((r) => r.role_id === activeRole)) {
          setActiveRole("ADMIN");
          setActiveUserRole("ADMIN");
        }
      })
      .catch(() => {});
    loadSessions(restoreSaved);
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

  const handleLogout = () => {
    clearAuthTokens();
    abortRef.current?.abort();
    setTurns([]);
    setSessions([]);
    setDrawerTurnId(null);
    setTab("ask");
    setAuthUser(null);
    setAuthNotice("");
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
    await updateSessionMeta(id, { is_pinned: nextPinned }).catch(() => {});
    loadSessions();
  };

  const handleDeleteSession = async (id: string) => {
    await deleteSessionRecord(id).catch(() => {});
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
    let cancelled = false;
    (async () => {
      try {
        const health = await fetchHealth();
        if (cancelled) return;
        const mode = health.auth_mode || "dev";
        setAuthMode(mode);
        if (mode === "dev") {
          setAuthChecked(true);
          loadMeta(true);
          return;
        }
        if (!getAccessToken()) {
          setAuthUser(null);
          setAuthChecked(true);
          return;
        }
        try {
          const user = await fetchAuthMe();
          if (cancelled) return;
          setAuthUser(user);
          setAuthChecked(true);
          loadMeta(true);
        } catch {
          if (cancelled) return;
          clearAuthTokens();
          setAuthUser(null);
          setAuthChecked(true);
        }
      } catch {
        if (!cancelled) {
          setAuthChecked(true);
          loadMeta(true);
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    const onExpired = () => {
      clearAuthTokens();
      abortRef.current?.abort();
      setAuthUser(null);
      setAuthNotice("登录凭证已过期或失效，请重新验证身份。");
    };
    window.addEventListener("noema:auth-expired", onExpired);
    return () => window.removeEventListener("noema:auth-expired", onExpired);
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

  const mentionCandidates = useMemo(
    () => filterMentionCandidates(input, domain),
    [input, domain],
  );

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
      await streamNaturalQuery(
        sessionId,
        question,
        (eventType, payload) => {
          setTurns((prev) =>
            prev.map((t) => {
              if (t.id !== id) return t;
              if (eventType === "CUSTOM" && payload.name === "progress") {
                return { ...t, timeline: upsertStep(t.timeline, payload) };
              }
              if (eventType === "CUSTOM" && payload.name === "clarification") {
                return {
                  ...settleTurn(t),
                  source: "clarify",
                  clarification: payload as unknown as ClarificationPayload,
                };
              }
              if (eventType === "CUSTOM" && payload.name === "result_snapshot") {
                return {
                  ...settleTurn(t),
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
                  ...settleTurn(t, true),
                  source: "error",
                  summary: String(payload.error || "执行失败"),
                  error_detail: (payload.error_detail as ErrorDetail | null) || null,
                };
              }
              if (eventType === "RUN_FINISHED") {
                return t.loading ? settleTurn(t) : t;
              }
              return t;
            }),
          );
        },
        controller.signal,
      );
      loadSessions();
    } catch (err) {
      if (err instanceof Error && err.name === "AbortError") {
        setTurns((prev) =>
          prev.map((t) =>
            t.id === id ? { ...settleTurn(t), source: "clarify", summary: "已中止当前提问" } : t,
          ),
        );
        return;
      }
      setTurns((prev) =>
        prev.map((t) =>
          t.id === id
            ? {
                ...settleTurn(t, true),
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
        prev.map((t) => (t.id === turnId ? { ...t, source: "error", summary: msg } : t)),
      );
    }
  };

  const handleDrill = async (turn: TurnItem, mode: "filter" | "breakdown", val: string) => {
    const curDim = turn.contract?.dimensions[0];
    const dims = primaryDataset?.dimensions || [];
    if (!turn.contract || !curDim) {
      await runQuestion(mode === "filter" ? `只看${val}` : `只看${val}，进一步拆解子维度`);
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
          t.id === id ? { ...settleTurn(t, true), source: "error", summary: msg } : t,
        ),
      );
    }
  };

  const activeDrawerTurn = turns.find((t) => t.id === drawerTurnId) || null;
  const primaryDataset = domain?.datasets[0];
  const isDemoWorkspace = workspaceStatus?.workspace_mode === "demo";
  const isWorkspaceEmpty = !domain || domain.datasets.length === 0;
  const starters = buildDynamicStarters(domain, isDemoWorkspace);
  const isAdmin =
    authMode !== "dev" ? Boolean(authUser?.roles.includes("ADMIN")) : activeRole === "ADMIN";
  const activeRoleObj = roles.find((r) => r.role_id === activeRole);
  const hasRestrictedRole = roles.some((r) => r.role_id === "REGIONAL_ANALYST");
  const roleShortLabel =
    authMode !== "dev"
      ? authUser?.user_id || `${authMode.toUpperCase()} 鉴权`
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

  if (!authChecked) {
    return <div className="app-shell" />;
  }

  if (authMode !== "dev" && !authUser) {
    return (
      <>
        <JwtAuthGate
          authMode={authMode}
          dark={dark}
          expiredNotice={authNotice}
          onToggleTheme={() => setDark((d) => !d)}
          onAuthenticated={(user) => {
            setAuthUser(user);
            setAuthNotice("");
            loadMeta(true);
          }}
        />
        <ToastHost />
      </>
    );
  }

  const handleGoHome = () => {
    setTab("ask");
    setDrawerTurnId(null);
    setHistoryOpen(false);
    window.scrollTo({ top: 0, behavior: "smooth" });
  };

  const handleSwitchTab = (next: MainTabKey, adminSub?: AdminSubTabKey) => {
    if (next === "admin" && !isAdmin) return;
    setTab(next);
    if (next === "admin" && adminSub) {
      setAdminSubTab(adminSub);
    }
  };

  const handleExportMdBrief = () => {
    const md = buildMarkdownBrief(domain?.domain || "report", turns);
    const blob = new Blob([md], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `noema_brief_${sessionId}.md`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const guideNode = (
    <OnboardingGuide
      open={guideOpen}
      isAdmin={isAdmin}
      activeRole={authMode !== "dev" ? (authUser?.roles[0] || "VIEWER") : activeRole}
      authMode={authMode}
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
        if (!isAdmin) return;
        setTab("admin");
        setAdminSubTab(sub);
      }}
      onSwitchRole={handleRoleSwitch}
    />
  );

  const askBodyNode = (
    <>
      {!isDemoWorkspace && !isWorkspaceEmpty && modelsState.mode !== "llm" && (
        <div
          className="status-banner err"
          style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: 8 }}
        >
          <span>
            当前尚未配置推理大模型，自有数据库无法生成自然语言查询计划。请先前往「治理台 → 模型配置」接入 OpenAI 兼容模型。
          </span>
          {isAdmin && (
            <button
              type="button"
              className="icon-btn"
              onClick={() => handleSwitchTab("admin", "models")}
            >
              去配置大模型
            </button>
          )}
        </div>
      )}

      {turns.length === 0 && (
        <CleanWelcomeHero
          isWorkspaceEmpty={isWorkspaceEmpty}
          isDemoWorkspace={isDemoWorkspace}
          isAdmin={isAdmin}
          hasLlm={hasLlm}
          hasDatasource={hasDatasource}
          hasSemanticModel={hasSemanticModel}
          workspaceSwitching={workspaceSwitching}
          guideOpen={guideOpen}
          domainSummaryOpen={domainSummaryOpen}
          domain={domain}
          workspaceStatus={workspaceStatus}
          modelsState={modelsState}
          activeRoleObj={activeRoleObj}
          activeRole={authMode !== "dev" ? (authUser?.roles.join(", ") || "-") : activeRole}
          totalMetrics={totalMetrics}
          totalDims={totalDims}
          latestFreshness={latestFreshness}
          starters={starters}
          onToggleDomainSummary={(next) =>
            setDomainSummaryOpen((v) => (next !== undefined ? next : !v))
          }
          onOpenAdmin={(sub) => handleSwitchTab("admin", sub)}
          onEnableDemo={handleEnableDemo}
          onOpenGuide={() => setGuideOpen(true)}
          onRunQuestion={runQuestion}
        />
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
          <button className="icon-btn" onClick={handleExportMdBrief}>
            <FileText size={12} /> 导出分析简报 (.md)
          </button>
        </div>
      )}

      {turns.map((turn) => (
        <TurnCard
          key={turn.id}
          turn={turn}
          dark={dark}
          primaryDataset={primaryDataset}
          drawerActive={drawerTurnId === turn.id}
          isPinned={Boolean(pinnedIds[turn.id])}
          onPinned={(tid) => setPinnedIds((p) => ({ ...p, [tid]: true }))}
          onGoBoard={() => setTab("board")}
          onToggleDrawer={(tid) => setDrawerTurnId((cur) => (cur === tid ? null : tid))}
          onRunQuestion={runQuestion}
          onPillChange={handlePillChange}
          onDrill={handleDrill}
        />
      ))}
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

  return (
    <div className="app-shell">
      <Topbar
        tab={tab}
        isDesktopWide={isDesktopWide}
        railOpen={railOpen}
        dark={dark}
        isAdmin={isAdmin}
        isDemoWorkspace={isDemoWorkspace}
        workspaceSwitching={workspaceSwitching}
        domain={domain}
        workspaceStatus={workspaceStatus}
        modelsState={modelsState}
        authMode={authMode}
        authUser={authUser}
        roles={roles}
        activeRole={activeRole}
        roleShortLabel={roleShortLabel}
        modelShortLabel={modelShortLabel}
        studioBusyLabel={studioBusyLabel}
        envMenuOpen={envMenuOpen}
        guideOpen={guideOpen}
        envMenuRef={envMenuRef}
        onToggleRailOrHistory={() => {
          loadSessions();
          if (tab === "ask" && isDesktopWide) {
            setRailOpen((v) => !v);
          } else {
            setHistoryOpen(true);
          }
        }}
        onGoHome={handleGoHome}
        onSwitchTab={handleSwitchTab}
        onOpenPalette={() => setPaletteOpen(true)}
        onToggleEnvMenu={() => setEnvMenuOpen((v) => !v)}
        onCloseEnvMenu={() => setEnvMenuOpen(false)}
        onRoleSwitch={handleRoleSwitch}
        onModelsStateChange={setModelsState}
        onEnableDemo={handleEnableDemo}
        onDisableDemo={handleDisableDemo}
        onToggleGuide={() => setGuideOpen((v) => !v)}
        onToggleTheme={() => setDark((d) => !d)}
        onLogout={authMode !== "dev" ? handleLogout : undefined}
      />

      {isDemoWorkspace && (
        <div className="demo-sandbox-banner" role="status">
          <span>
            当前处于<strong>隔离演示沙箱</strong>（内置销售样例库，不影响您的真实工作区与数据库配置）
          </span>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            {isAdmin && (
              <>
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
              </>
            )}
          </div>
        </div>
      )}

      {authMode === "dev" && activeRole !== "ADMIN" && (
        <div className="role-posture-banner" role="status">
          <span>
            当前处于「<strong>{activeRoleObj?.display_name || activeRole}</strong>」视角——行级权限与列脱敏策略实时生效中，治理台已隐藏。
          </span>
          <button type="button" className="icon-btn" onClick={() => handleRoleSwitch("ADMIN")}>
            <RotateCcw size={12} /> 恢复管理员视角
          </button>
        </div>
      )}

      {useDockedWorkbench ? (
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
      ) : (
        <>
          <main className={`main-container ${tab === "admin" && isAdmin ? "wide" : ""}`}>
            {guideNode}
            <Suspense fallback={<div className="status-banner">正在加载视图模块…</div>}>
              {tab === "board" && (
                <LazyBentoBoard
                  dataset={primaryDataset}
                  dark={dark}
                  latestTs={latestFreshness}
                  isDemoWorkspace={isDemoWorkspace}
                  onGoStudio={() => handleSwitchTab("admin", "studio")}
                  onEnableDemo={handleEnableDemo}
                  onJumpToWhy={(prefill) => {
                    if (prefill) setWhyPrefill({ ...prefill, seq: Date.now() });
                    setTab("why");
                  }}
                />
              )}
              {tab === "why" && (
                <LazyWhyPanel
                  dataset={primaryDataset}
                  prefill={whyPrefill}
                  latestTs={latestFreshness}
                  isDemoWorkspace={isDemoWorkspace}
                  onGoStudio={() => handleSwitchTab("admin", "studio")}
                  onEnableDemo={handleEnableDemo}
                />
              )}
            </Suspense>
            {isAdmin && (
              <AdminWorkspace
                active={tab === "admin"}
                adminSubTab={adminSubTab}
                studioMounted={studioMounted}
                studioBusyLabel={studioBusyLabel}
                isDemoWorkspace={isDemoWorkspace}
                primaryDataset={primaryDataset}
                activeRole={activeRole}
                onSelectSubTab={setAdminSubTab}
                onPublished={() => loadMeta()}
                onGoAsk={() => setTab("ask")}
                onSelectRole={handleRoleSwitch}
                onBusyChange={setStudioBusyLabel}
              />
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
      )}

      <CommandPalette
        open={paletteOpen}
        assets={assets}
        isAdmin={isAdmin}
        onClose={() => setPaletteOpen(false)}
        onRunQuestion={runQuestion}
        onSwitchTab={handleSwitchTab}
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
