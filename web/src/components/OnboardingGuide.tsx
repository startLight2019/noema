import { useEffect, useState } from "react";
import { CheckCircle2, Compass, Play, RotateCcw, Shield, Sparkles, X } from "lucide-react";

interface Props {
  open: boolean;
  isAdmin: boolean;
  activeRole: string;
  authMode?: "dev" | "jwt";
  sampleQuestion: string;
  onClose: () => void;
  onTryAsk: (question: string) => void;
  onOpenBoard: () => void;
  onOpenAdmin: (sub: "studio" | "semantic" | "policies" | "calibration" | "audit" | "harness") => void;
  onSwitchRole: (roleId: string) => void;
}

const STORAGE_KEY = "noema_onboarding_done_steps";

export function OnboardingGuide({
  open,
  isAdmin,
  activeRole,
  authMode,
  sampleQuestion,
  onClose,
  onTryAsk,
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

  const steps = [
    {
      id: "ask",
      title: "1. 用大白话查第一张图（零门槛）",
      desc: "无需写 SQL，点下方按钮直接问一句；出图后可切换「占比图」、悬停表格「口径ⓘ」看计算公式、点击柱子继续下钻。",
      actions: (
        <button
          className="send-btn"
          style={{ padding: "6px 12px", fontSize: 12 }}
          onClick={() => {
            markDone("ask");
            onTryAsk(sampleQuestion);
          }}
        >
          <Play size={12} style={{ marginRight: 4, verticalAlign: "-1px" }} />
          帮我试问一句
        </button>
      ),
    },
    {
      id: "studio",
      title: "2. 零代码接入表与文档防注入",
      desc: "进入「治理台 → 数据接入」，勾好表后点「填入体验素材」或上传 Word 文档，亲眼看系统如何拦掉恶意删库指令并生成标准口径。",
      actions: isAdmin ? (
        <button
          className="icon-btn"
          onClick={() => {
            markDone("studio");
            onOpenAdmin("studio");
          }}
        >
          <Sparkles size={12} /> 去体验数据接入
        </button>
      ) : (
        <span style={{ fontSize: 11, color: "var(--text-muted)" }}>需管理员视角操作</span>
      ),
    },
    {
      id: "rls",
      title: "3. 亲测“千人千面”数据行权限隔离",
      desc: "切为「区域业务分析师」后，顶部「治理台」会自动隐身，问同一句话系统也只会放行本人管辖区域的数据。",
      actions:
        authMode === "jwt" ? (
          <span style={{ fontSize: 11, color: "var(--governed)" }}>当前为 JWT 生产鉴权模式</span>
        ) : activeRole === "ADMIN" ? (
          <button
            className="icon-btn"
            onClick={() => {
              markDone("rls");
              onSwitchRole("REGIONAL_ANALYST");
            }}
          >
            <Shield size={12} /> 切为分析师体验隔离
          </button>
        ) : (
          <button
            className="icon-btn"
            style={{ borderColor: "var(--accent)", color: "var(--accent)" }}
            onClick={() => {
              markDone("rls");
              onSwitchRole("ADMIN");
            }}
          >
            <RotateCcw size={12} /> 恢复管理员视角
          </button>
        ),
    },
    {
      id: "ops",
      title: "4. 盯紧异动看板 & 一键跑安全门禁",
      desc: "把常看卡片 Pin 到「活看板」开启自动巡检；管理员可在「评测门禁」1 秒跑完 65 题全自动回归测试。",
      actions: (
        <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
          <button
            className="icon-btn"
            onClick={() => {
              markDone("ops");
              onOpenBoard();
            }}
          >
            去活看板
          </button>
          {isAdmin && (
            <button
              className="icon-btn"
              onClick={() => {
                markDone("ops");
                onOpenAdmin("harness");
              }}
            >
              跑 65 题门禁
            </button>
          )}
        </div>
      ),
    },
  ];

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
          <strong style={{ fontSize: 14.5 }}>3 分钟互动上手引导</strong>
          <span className="badge governed" style={{ cursor: "default", padding: "2px 8px", fontSize: 11 }}>
            已完成 {doneSteps.length} / 4 步
          </span>
          <span style={{ fontSize: 12, color: "var(--text-muted)" }}>
            跟着下面 4 步点一点，立刻体验智能问数、文档防注入与权限隔离。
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
