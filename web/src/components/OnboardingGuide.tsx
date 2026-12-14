import { useEffect, useState } from "react";
import { CheckCircle2, Compass, Play, RotateCcw, Shield, Sparkles, X } from "lucide-react";

interface Props {
  open: boolean;
  isAdmin: boolean;
  activeRole: string;
  authMode?: "dev" | "jwt" | "oidc";
  hasRestrictedRole?: boolean;
  isDemoWorkspace?: boolean;
  isWorkspaceEmpty?: boolean;
  sampleQuestion: string;
  onClose: () => void;
  onTryAsk: (question: string) => void;
  onEnableDemo?: () => void;
  onOpenBoard: () => void;
  onOpenAdmin: (sub: "studio" | "semantic" | "policies" | "models" | "embed" | "calibration" | "audit" | "harness") => void;
  onSwitchRole: (roleId: string) => void;
}

const STORAGE_KEY = "noema_onboarding_done_steps";

export function OnboardingGuide({
  open,
  isAdmin,
  activeRole,
  authMode,
  hasRestrictedRole = false,
  isDemoWorkspace = false,
  isWorkspaceEmpty = false,
  sampleQuestion,
  onClose,
  onTryAsk,
  onEnableDemo,
  onOpenBoard,
  onOpenAdmin,
  onSwitchRole,
}: Props) {
  const [doneSteps, setDoneSteps] = useState<string[]>(() => {
    try {
      const raw = localStorage.getItem(STORAGE_KEY);
      return raw ? (JSON.parse(raw) as string[]) : [];
    } catch {
      return [];
    }
  });

  useEffect(() => {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(doneSteps));
    } catch {
      // ignore storage errors
    }
  }, [doneSteps]);

  if (!open) return null;

  const markDone = (stepId: string) => {
    setDoneSteps((prev) => (prev.includes(stepId) ? prev : [...prev, stepId]));
  };

  const steps = isAdmin
    ? [
        {
          id: "studio",
          title: "1. 连接你的数据库 & 勾选业务表",
          desc: "先填入 MySQL / PG 信息并勾选开放给 AI 的表；暂未备库时，也可直接用内置演示库体验。",
          actions: (
            <button
              className="send-btn"
              style={{ padding: "6px 12px", fontSize: 12 }}
              onClick={() => {
                markDone("studio");
                onOpenAdmin("studio");
              }}
            >
              <Sparkles size={12} style={{ marginRight: 4, verticalAlign: "-1px" }} />
              去配置我的数据库与表
            </button>
          ),
        },
        {
          id: "glossary",
          title: "2. 补充口径（可选）并一键建模发布",
          desc: "可按表注释全自动生成语义模型，或上传 .docx/.md 业务说明书，自动剥离恶意注入后热发布。",
          actions: (
            <button
              className="icon-btn"
              onClick={() => {
                markDone("glossary");
                onOpenAdmin("studio");
              }}
            >
              <Sparkles size={12} /> 去生成并发布模型
            </button>
          ),
        },
        {
          id: "ask",
          title: "3. 用大白话向你的业务表提第一问",
          desc:
            isWorkspaceEmpty && !isDemoWorkspace
              ? "接好自己的数据库与模型后即可直接提问；想先零配置体验，也可一键启用内置演示沙箱。"
              : "点下方按钮用自然语言问一句；出图后可切换「占比图」、悬停表头「口径ⓘ」或点击柱子下钻。",
          actions:
            isWorkspaceEmpty && !isDemoWorkspace && onEnableDemo ? (
              <button
                className="icon-btn"
                style={{ borderColor: "var(--governed)", color: "var(--governed)" }}
                onClick={() => {
                  markDone("ask");
                  onEnableDemo();
                }}
              >
                <Play size={12} /> 一键启用演示沙箱体验
              </button>
            ) : (
              <button
                className="icon-btn"
                style={{ borderColor: "var(--governed)", color: "var(--governed)" }}
                onClick={() => {
                  markDone("ask");
                  onTryAsk(sampleQuestion);
                }}
              >
                <Play size={12} /> 帮我试问一句
              </button>
            ),
        },
        {
          id: "ops",
          title: "4. 体验行权限隔离 & 看板 / 门禁",
          desc: hasRestrictedRole
            ? "切为受限业务角色体验数据行隔离，也可 Pin 卡片到「活看板」或一键跑 65 题安全门禁。"
            : "前往「权限中心」为业务表配置行级权限与列脱敏，也可一键跑 65 题安全门禁。",
          actions: (
            <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
              {authMode === "jwt" || authMode === "oidc" ? (
                <span style={{ fontSize: 12, color: "var(--governed)" }}>
                  当前为 {authMode.toUpperCase()} 生产鉴权模式
                </span>
              ) : hasRestrictedRole ? (
                <button
                  className="icon-btn"
                  onClick={() => {
                    markDone("ops");
                    onSwitchRole("REGIONAL_ANALYST");
                  }}
                >
                  <Shield size={12} /> 切为受限角色体验隔离
                </button>
              ) : (
                <button
                  className="icon-btn"
                  onClick={() => {
                    markDone("ops");
                    onOpenAdmin("policies");
                  }}
                >
                  <Shield size={12} /> 去权限中心新建受限角色
                </button>
              )}
              <button
                className="icon-btn"
                onClick={() => {
                  markDone("ops");
                  onOpenBoard();
                }}
              >
                去活看板
              </button>
              <button
                className="icon-btn"
                onClick={() => {
                  markDone("ops");
                  onOpenAdmin("harness");
                }}
              >
                跑 65 题门禁
              </button>
            </div>
          ),
        },
      ]
    : [
        {
          id: "analyst_ask",
          title: "1. 用业务大白话提出第一问",
          desc: "输入 @ 可随时联想已治理指标与维度，按 ⌘K 唤起常用授权报表。",
          actions: (
            <button
              className="send-btn"
              style={{ padding: "6px 12px", fontSize: 12 }}
              onClick={() => {
                markDone("analyst_ask");
                onTryAsk(sampleQuestion);
              }}
            >
              <Play size={12} style={{ marginRight: 4, verticalAlign: "-1px" }} />
              帮我试问一句
            </button>
          ),
        },
        {
          id: "analyst_verify",
          title: "2. 改胶囊重算 & 查口径证据链",
          desc: "出图后可直接修改维度、指标胶囊实现 0 LLM 秒级重算，点击「证据抽屉」核对 SQL 与文档出处。",
          actions: (
            <button
              className="icon-btn"
              style={{ borderColor: "var(--governed)", color: "var(--governed)" }}
              onClick={() => {
                markDone("analyst_verify");
                onTryAsk(sampleQuestion);
              }}
            >
              <Sparkles size={12} /> 在问数结果中体验
            </button>
          ),
        },
        {
          id: "analyst_board",
          title: "3. 固定到活看板 & 发起根因分析",
          desc: "将常用分析结果 Pin 到「活看板」自动重算，发现波动时一键跳转到「根因调查」定位主因维度。",
          actions: (
            <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
              <button
                className="icon-btn"
                onClick={() => {
                  markDone("analyst_board");
                  onOpenBoard();
                }}
              >
                去活看板
              </button>
              {authMode !== "jwt" && authMode !== "oidc" && activeRole !== "ADMIN" && (
                <button
                  className="icon-btn"
                  style={{ borderColor: "var(--accent)", color: "var(--accent)" }}
                  onClick={() => onSwitchRole("ADMIN")}
                >
                  <RotateCcw size={12} /> 恢复管理员视角
                </button>
              )}
            </div>
          ),
        },
      ];

  const completedInMode = steps.filter((s) => doneSteps.includes(s.id)).length;

  return (
    <section
      className="turn-card"
      style={{
        marginBottom: 18,
        borderColor: "color-mix(in srgb, var(--governed) 40%, var(--border))",
        background: "var(--surface)",
      }}
    >
      <div className="turn-header" style={{ marginBottom: 10 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          <Compass size={16} color="var(--governed)" />
          <h2 style={{ margin: 0, fontSize: 15, fontWeight: 600 }}>3 分钟互动上手引导</h2>
          <span className="badge governed" style={{ cursor: "default", padding: "2px 8px", fontSize: 12 }}>
            已完成 {completedInMode} / {steps.length} 步
          </span>
          <span style={{ fontSize: 12, color: "var(--text-muted)" }}>
            {isAdmin
              ? `跟着下面 ${steps.length} 步点一点，立刻体验智能问数、文档防注入与权限隔离。`
              : "当前为业务分析师视角，跟随 3 步快速掌握自助问数、免模型重算与归因分析。"}
          </span>
        </div>
        <div style={{ display: "flex", gap: 6 }}>
          {doneSteps.length > 0 && (
            <button className="icon-btn" onClick={() => setDoneSteps([])} title="重置引导进度">
              重置
            </button>
          )}
          <button className="icon-btn" onClick={onClose} aria-label="收起引导">
            <X size={13} /> 收起
          </button>
        </div>
      </div>

      <div
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fit, minmax(230px, 1fr))",
          gap: 10,
        }}
      >
        {steps.map((s) => {
          const isDone = doneSteps.includes(s.id);
          return (
            <div
              key={s.id}
              style={{
                display: "flex",
                flexDirection: "column",
                justifyContent: "space-between",
                gap: 10,
                padding: 12,
                borderRadius: 10,
                border: `1px solid ${isDone ? "var(--governed)" : "var(--border)"}`,
                background: isDone ? "var(--governed-soft)" : "var(--bg)",
              }}
            >
              <div>
                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 6 }}>
                  <strong style={{ fontSize: 12.5 }}>{s.title}</strong>
                  {isDone && <CheckCircle2 size={14} color="var(--governed)" style={{ flexShrink: 0 }} />}
                </div>
                <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 6, lineHeight: 1.5 }}>
                  {s.desc}
                </div>
              </div>
              <div>{s.actions}</div>
            </div>
          );
        })}
      </div>
    </section>
  );
}
