import { CheckCircle2, Compass, Database, Play } from "lucide-react";
import type { ModelsState, WorkspaceStatus } from "../api";
import type { RolePolicyItem, SemanticDomainMeta } from "../types";
import { formatDomainDisplay } from "../utils/workbench";
import type { AdminSubTabKey } from "./CommandPalette";

interface Props {
  isWorkspaceEmpty: boolean;
  isDemoWorkspace: boolean;
  isAdmin: boolean;
  hasLlm: boolean;
  hasDatasource: boolean;
  hasSemanticModel: boolean;
  workspaceSwitching: boolean;
  guideOpen: boolean;
  domainSummaryOpen: boolean;
  domain: SemanticDomainMeta | null;
  workspaceStatus: WorkspaceStatus | null;
  modelsState: ModelsState;
  activeRoleObj?: RolePolicyItem;
  activeRole: string;
  totalMetrics: number;
  totalDims: number;
  latestFreshness: string | null;
  starters: string[];
  onToggleDomainSummary: (next?: boolean) => void;
  onOpenAdmin: (sub: AdminSubTabKey) => void;
  onEnableDemo: () => void;
  onOpenGuide: () => void;
  onRunQuestion: (q: string) => void;
}

export function CleanWelcomeHero({
  isWorkspaceEmpty,
  isDemoWorkspace,
  isAdmin,
  hasLlm,
  hasDatasource,
  hasSemanticModel,
  workspaceSwitching,
  guideOpen,
  domainSummaryOpen,
  domain,
  workspaceStatus,
  modelsState,
  activeRoleObj,
  activeRole,
  totalMetrics,
  totalDims,
  latestFreshness,
  starters,
  onToggleDomainSummary,
  onOpenAdmin,
  onEnableDemo,
  onOpenGuide,
  onRunQuestion,
}: Props) {
  if (isWorkspaceEmpty) {
    return (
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
              <button type="button" className="icon-btn" onClick={() => onOpenAdmin("models")}>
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
              <button type="button" className="icon-btn" onClick={() => onOpenAdmin("studio")}>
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
              <button type="button" className="icon-btn" onClick={() => onOpenAdmin("studio")}>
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
              onClick={() => onOpenAdmin("studio")}
            >
              <Database size={13} style={{ marginRight: 6, verticalAlign: "-2px" }} />
              接入我的数据库与模型
            </button>
          )}
          {isAdmin && (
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
              onClick={onEnableDemo}
            >
              <Play size={13} /> {workspaceSwitching ? "正在开启演示…" : "一键试用演示沙箱"}
            </button>
          )}
          {!guideOpen && (
            <button type="button" className="icon-btn" style={{ padding: "8px 14px" }} onClick={onOpenGuide}>
              <Compass size={13} /> 3 分钟上手引导
            </button>
          )}
        </div>
      </section>
    );
  }

  return (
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
          onClick={() => onToggleDomainSummary()}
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
            <button type="button" className="icon-btn" onClick={() => onToggleDomainSummary(false)}>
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
          <button key={q} className="starter-chip" onClick={() => onRunQuestion(q)}>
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
              onClick={() => onOpenAdmin("studio")}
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
              onClick={onOpenGuide}
            >
              <Compass size={13} /> 3 分钟互动上手引导
            </button>
          )}
        </div>
      )}
    </section>
  );
}
