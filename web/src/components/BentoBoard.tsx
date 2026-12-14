import { lazy, Suspense, useEffect, useState } from "react";
import { Activity, BarChart3, Bell, Clock, RefreshCw, ShieldCheck, Table2, Trash2, TrendingUp } from "lucide-react";
import {
  computeDefaultPeriods,
  configurePulseScheduler,
  createPulseRule,
  deleteBoardCard,
  deletePulseRule,
  fetchBoardCards,
  fetchPulseAlerts,
  fetchPulseRules,
  fetchPulseScheduler,
  runPulseCheck,
} from "../api";
const LazyChartView = lazy(() => import("./ChartView"));
import { ConfirmDialog } from "./ConfirmDialog";
import { notifyToast } from "./ToastHost";
import type { WhyPrefill } from "./WhyPanel";
import type { BoardCardLive, DatasetMeta, PulseAlertItem, PulseRuleItem, PulseSchedulerStatus } from "../types";

interface Props {
  dataset: DatasetMeta | undefined;
  dark?: boolean;
  latestTs?: string | null;
  isDemoWorkspace?: boolean;
  onGoStudio?: () => void;
  onEnableDemo?: () => void;
  onJumpToWhy: (prefill?: Omit<WhyPrefill, "seq">) => void;
}

export function BentoBoard({
  dataset,
  dark = false,
  latestTs,
  isDemoWorkspace = false,
  onGoStudio,
  onEnableDemo,
  onJumpToWhy,
}: Props) {
  const [cards, setCards] = useState<BoardCardLive[]>([]);
  const [cardModes, setCardModes] = useState<Record<string, "chart" | "table">>({});
  const [rules, setRules] = useState<PulseRuleItem[]>([]);
  const [alerts, setAlerts] = useState<PulseAlertItem[]>([]);
  const [scheduler, setScheduler] = useState<PulseSchedulerStatus | null>(null);
  const [intervalMinutes, setIntervalMinutes] = useState("5");
  const [loadingBoard, setLoadingBoard] = useState(false);
  const [runningPulse, setRunningPulse] = useState(false);

  const additiveMetrics = dataset?.metrics.filter((m) => m.additive) ?? dataset?.metrics ?? [];
  const defaults = computeDefaultPeriods(dataset?.name, latestTs);
  const [newRuleName, setNewRuleName] = useState("");
  const [newMetric, setNewMetric] = useState(additiveMetrics[0]?.name || "");
  const [newThreshold, setNewThreshold] = useState("15");
  const [newDirection, setNewDirection] = useState<PulseRuleItem["direction"]>("any");
  const [baseStart, setBaseStart] = useState(defaults.baseStart);
  const [baseEnd, setBaseEnd] = useState(defaults.baseEnd);
  const [currStart, setCurrStart] = useState(defaults.currStart);
  const [currEnd, setCurrEnd] = useState(defaults.currEnd);
  const [webhookChannel, setWebhookChannel] = useState<"generic" | "wecom" | "feishu">("generic");
  const [webhookUrl, setWebhookUrl] = useState("");
  const [pendingDeleteCard, setPendingDeleteCard] = useState<BoardCardLive | null>(null);
  const [pendingDeleteRule, setPendingDeleteRule] = useState<PulseRuleItem | null>(null);

  useEffect(() => {
    if (!dataset) return;
    const candidates = dataset.metrics.filter((m) => m.additive);
    const list = candidates.length > 0 ? candidates : dataset.metrics;
    if (list.length > 0 && !list.some((m) => m.name === newMetric)) {
      setNewMetric(list[0].name);
    }
    const next = computeDefaultPeriods(dataset.name, latestTs);
    setBaseStart(next.baseStart);
    setBaseEnd(next.baseEnd);
    setCurrStart(next.currStart);
    setCurrEnd(next.currEnd);
  }, [dataset, newMetric, latestTs]);

  const reload = async () => {
    setLoadingBoard(true);
    try {
      const [c, r, hist, sched] = await Promise.all([
        fetchBoardCards(),
        fetchPulseRules(),
        fetchPulseAlerts(20),
        fetchPulseScheduler(),
      ]);
      setCards(c);
      setRules(r);
      setAlerts(hist);
      setScheduler(sched);
      setIntervalMinutes(String(Math.max(1, Math.round((sched.interval_seconds || 300) / 60))));
    } finally {
      setLoadingBoard(false);
    }
  };

  useEffect(() => {
    if (!dataset) {
      setCards([]);
      setRules([]);
      setAlerts([]);
      return;
    }
    reload().catch(() => {});
  }, [dataset?.name, isDemoWorkspace]);

  const handleRunPulse = async () => {
    setRunningPulse(true);
    try {
      const res = await runPulseCheck({
        webhook_url: webhookUrl.trim() || undefined,
        channel: webhookChannel,
      });
      setAlerts(res.alerts);
      const [hist, sched] = await Promise.all([fetchPulseAlerts(20), fetchPulseScheduler()]);
      if (hist.length > 0) setAlerts(hist);
      setScheduler(sched);
      notifyToast({
        ok: true,
        text: res.notified_count > 0
          ? `巡检完成并推送 ${res.notified_count} 条异动通知。`
          : `巡检完成，共评估 ${res.alerts.length} 条规则。`,
      });
    } catch (err) {
      notifyToast({ ok: false, text: err instanceof Error ? err.message : "巡检失败" });
    } finally {
      setRunningPulse(false);
    }
  };

  const handleToggleScheduler = async (nextEnabled: boolean) => {
    const mins = Math.max(1, Number(intervalMinutes || "5"));
    try {
      const next = await configurePulseScheduler({
        enabled: nextEnabled,
        interval_seconds: mins * 60,
        webhook_url: webhookUrl.trim() || undefined,
        channel: webhookChannel,
      });
      setScheduler(next);
      notifyToast({
        ok: true,
        text: next.enabled ? `已开启后台巡检（每 ${mins} 分钟）。` : "已暂停后台定时巡检。",
      });
    } catch (err) {
      notifyToast({ ok: false, text: err instanceof Error ? err.message : "更新调度失败" });
    }
  };

  const handleAddRule = async () => {
    if (!dataset || !newRuleName.trim()) {
      notifyToast({ ok: false, text: "请输入监控规则名称。" });
      return;
    }
    const metricName = newMetric || additiveMetrics[0]?.name || "";
    if (!metricName) {
      notifyToast({ ok: false, text: "当前数据集暂无可用于监控的指标。" });
      return;
    }
    const pct = Math.max(0.01, Number(newThreshold || "15") / 100);
    try {
      await createPulseRule({
        id: `pulse-${Date.now().toString(36)}`,
        name: newRuleName.trim(),
        dataset: dataset.name,
        metric: metricName,
        base_period: { start: baseStart, end: baseEnd },
        current_period: { start: currStart, end: currEnd },
        threshold_pct: pct,
        direction: newDirection,
      });
      setNewRuleName("");
      notifyToast({ ok: true, text: `已添加监控规则「${newRuleName.trim()}」。` });
      await reload();
    } catch (err) {
      notifyToast({ ok: false, text: err instanceof Error ? err.message : "创建监控规则失败" });
    }
  };

  const handleConfirmDeleteCard = async () => {
    if (!pendingDeleteCard) return;
    const target = pendingDeleteCard;
    setPendingDeleteCard(null);
    await deleteBoardCard(target.id);
    notifyToast({ ok: true, text: `已移除看板卡片「${target.title}」。` });
    await reload();
  };

  const handleConfirmDeleteRule = async () => {
    if (!pendingDeleteRule) return;
    const target = pendingDeleteRule;
    setPendingDeleteRule(null);
    await deletePulseRule(target.id);
    notifyToast({ ok: true, text: `已删除监控规则「${target.name}」。` });
    await reload();
  };

  if (!dataset) {
    return (
      <section className="turn-card">
        <h2 className="turn-question">Bento 网格活看板 &amp; Pulse 异动监控</h2>
        <p style={{ fontSize: 13, color: "var(--text-muted)", margin: "8px 0 14px", lineHeight: 1.6 }}>
          当前工作区尚未接入业务数据集与语义模型。连接您的数据库并发布语义模型后，即可固定活看板卡片与配置企微/飞书异动巡检；也可先开启隔离演示沙箱体验完整功能。
        </p>
        <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
          {onGoStudio && (
            <button type="button" className="send-btn" onClick={onGoStudio}>
              前往数据接入与建模
            </button>
          )}
          {!isDemoWorkspace && onEnableDemo && (
            <button
              type="button"
              className="icon-btn"
              style={{ borderColor: "var(--governed)", color: "var(--governed)", fontWeight: 600 }}
              onClick={onEnableDemo}
            >
              一键试用演示沙箱
            </button>
          )}
        </div>
      </section>
    );
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
      <section className="turn-card" style={{ marginBottom: 0 }}>
        <div className="turn-header" style={{ marginBottom: cards.length === 0 ? 12 : 0 }}>
          <div>
            <h2 className="turn-question">Bento 网格活看板</h2>
            <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 4 }}>
              每个卡片均由治理契约驱动并受当前用户行权限保护，刷新即刻重算实时数据。
            </div>
          </div>
          <button className="icon-btn" onClick={() => reload()} disabled={loadingBoard}>
            <RefreshCw size={13} /> {loadingBoard ? "刷新中…" : "实时刷新"}
          </button>
        </div>

        {cards.length === 0 && (
          <div style={{ padding: 24, textAlign: "center", color: "var(--text-muted)", fontSize: 13 }}>
            暂无已固定卡片。在“问数台”任意治理卡片右上角点击 <strong>Pin 到活看板</strong> 即可收藏。
          </div>
        )}
      </section>

      {cards.length > 0 && (
        <div className="bento-grid">
          {cards.map((card) => {
            const exec = card.execution;
            const cols = exec?.columns ?? [];
            const rows = exec?.rows ?? [];
            const numCol = cols.find(
              (c, idx) =>
                idx > 0 &&
                rows.some((r) => typeof r[c] === "number" && Number.isFinite(Number(r[c]))),
            ) || cols.find((c) => rows.some((r) => typeof r[c] === "number"));
            const dimCol = cols[0] && cols[0] !== numCol ? cols[0] : null;
            const canChart = Boolean(exec && numCol && cols.length >= 2 && rows.length > 0);
            const activeMode = cardModes[card.id] || (canChart ? "chart" : "table");

            const numLabel = numCol
              ? dataset?.metrics.find((m) => m.name === numCol)?.label || numCol
              : "";
            const totalSum = numCol
              ? rows.reduce((sum, r) => sum + (typeof r[numCol] === "number" ? Number(r[numCol]) : 0), 0)
              : null;
            const topRow =
              numCol && dimCol && rows.length > 0
                ? [...rows].sort(
                    (a, b) => Number(b[numCol] ?? 0) - Number(a[numCol] ?? 0),
                  )[0]
                : null;

            if (!dataset) {
    return (
      <section className="turn-card">
        <h2 className="turn-question">Bento 网格活看板 &amp; Pulse 异动监控</h2>
        <p style={{ fontSize: 13, color: "var(--text-muted)", margin: "8px 0 14px", lineHeight: 1.6 }}>
          当前工作区尚未接入业务数据集与语义模型。连接您的数据库并发布语义模型后，即可固定活看板卡片与配置企微/飞书异动巡检；也可先开启隔离演示沙箱体验完整功能。
        </p>
        <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
          {onGoStudio && (
            <button type="button" className="send-btn" onClick={onGoStudio}>
              前往数据接入与建模
            </button>
          )}
          {!isDemoWorkspace && onEnableDemo && (
            <button
              type="button"
              className="icon-btn"
              style={{ borderColor: "var(--governed)", color: "var(--governed)", fontWeight: 600 }}
              onClick={onEnableDemo}
            >
              一键试用演示沙箱
            </button>
          )}
        </div>
      </section>
    );
  }

  return (
              <article key={card.id} className="turn-card bento-card">
                <div className="turn-header" style={{ marginBottom: 8 }}>
                  <strong style={{ fontSize: 14 }}>{card.title}</strong>
                  <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                    {canChart && (
                      <button
                        type="button"
                        className="icon-btn"
                        title={activeMode === "chart" ? "切换为明细表格" : "切换为可视化图表"}
                        onClick={() =>
                          setCardModes((m) => ({
                            ...m,
                            [card.id]: activeMode === "chart" ? "table" : "chart",
                          }))
                        }
                      >
                        {activeMode === "chart" ? <Table2 size={12} /> : <BarChart3 size={12} />}
                        {activeMode === "chart" ? "表格" : "图表"}
                      </button>
                    )}
                    <button
                      className="icon-btn"
                      title="带入指标与周期至根因调查"
                      aria-label={`对 ${card.title} 发起根因调查`}
                      onClick={() =>
                        onJumpToWhy({
                          metric: card.contract.metrics[0],
                          baseStart,
                          baseEnd,
                          currStart,
                          currEnd,
                        })
                      }
                    >
                      <TrendingUp size={12} />
                    </button>
                    <button
                      className="icon-btn"
                      title="移除"
                      aria-label={`移除看板卡片 ${card.title}`}
                      onClick={() => setPendingDeleteCard(card)}
                    >
                      <Trash2 size={12} />
                    </button>
                  </div>
                </div>

                {card.error ? (
                  <div className="status-banner err" style={{ marginBottom: 0 }}>{card.error}</div>
                ) : exec ? (
                  <>
                    {totalSum !== null && numLabel && (
                      <div className="bento-kpi-strip">
                        <div>
                          <div style={{ fontSize: 12, color: "var(--text-muted)" }}>{numLabel}汇总</div>
                          <div className="mono" style={{ fontSize: 20, fontWeight: 700, marginTop: 2 }}>
                            {totalSum.toLocaleString("zh-CN", { maximumFractionDigits: 2 })}
                          </div>
                        </div>
                        {topRow && dimCol && numCol && (
                          <div style={{ fontSize: 12, color: "var(--text-muted)", textAlign: "right" }}>
                            领先：{String(topRow[dimCol] ?? "")}（
                            <span className="mono" style={{ color: "var(--text)", fontWeight: 600 }}>
                              {Number(topRow[numCol] ?? 0).toLocaleString("zh-CN", { maximumFractionDigits: 2 })}
                            </span>
                            ）
                          </div>
                        )}
                      </div>
                    )}

                    {activeMode === "chart" && canChart ? (
                      <Suspense fallback={<div className="status-banner">正在加载图表…</div>}>
                        <LazyChartView
                          columns={exec.columns}
                          rows={exec.rows}
                          dark={dark}
                          dataset={dataset}
                          question={card.title}
                          compact
                        />
                      </Suspense>
                    ) : (
                      <div style={{ overflowX: "auto" }}>
                        <table className="data-table" style={{ fontSize: 12 }}>
                          <thead>
                            <tr>
                              {exec.columns.map((c) => {
                                const sample = exec.rows.find((row) => row[c] !== null && row[c] !== undefined)?.[c];
                                const isNum = typeof sample === "number";
                                const label =
                                  dataset?.metrics.find((m) => m.name === c)?.label ||
                                  dataset?.dimensions.find((d) => d.name === c)?.aliases[0] ||
                                  c;
                                if (!dataset) {
    return (
      <section className="turn-card">
        <h2 className="turn-question">Bento 网格活看板 &amp; Pulse 异动监控</h2>
        <p style={{ fontSize: 13, color: "var(--text-muted)", margin: "8px 0 14px", lineHeight: 1.6 }}>
          当前工作区尚未接入业务数据集与语义模型。连接您的数据库并发布语义模型后，即可固定活看板卡片与配置企微/飞书异动巡检；也可先开启隔离演示沙箱体验完整功能。
        </p>
        <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
          {onGoStudio && (
            <button type="button" className="send-btn" onClick={onGoStudio}>
              前往数据接入与建模
            </button>
          )}
          {!isDemoWorkspace && onEnableDemo && (
            <button
              type="button"
              className="icon-btn"
              style={{ borderColor: "var(--governed)", color: "var(--governed)", fontWeight: 600 }}
              onClick={onEnableDemo}
            >
              一键试用演示沙箱
            </button>
          )}
        </div>
      </section>
    );
  }

  return (
                                  <th key={c} className={isNum ? "num" : undefined}>
                                    {label}
                                  </th>
                                );
                              })}
                            </tr>
                          </thead>
                          <tbody>
                            {exec.rows.slice(0, 6).map((r, idx) => (
                              <tr key={idx}>
                                {exec.columns.map((c) => {
                                  const v = r[c];
                                  const text =
                                    typeof v === "number"
                                      ? v.toLocaleString("zh-CN", { maximumFractionDigits: 2 })
                                      : String(v ?? "");
                                  if (!dataset) {
    return (
      <section className="turn-card">
        <h2 className="turn-question">Bento 网格活看板 &amp; Pulse 异动监控</h2>
        <p style={{ fontSize: 13, color: "var(--text-muted)", margin: "8px 0 14px", lineHeight: 1.6 }}>
          当前工作区尚未接入业务数据集与语义模型。连接您的数据库并发布语义模型后，即可固定活看板卡片与配置企微/飞书异动巡检；也可先开启隔离演示沙箱体验完整功能。
        </p>
        <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
          {onGoStudio && (
            <button type="button" className="send-btn" onClick={onGoStudio}>
              前往数据接入与建模
            </button>
          )}
          {!isDemoWorkspace && onEnableDemo && (
            <button
              type="button"
              className="icon-btn"
              style={{ borderColor: "var(--governed)", color: "var(--governed)", fontWeight: 600 }}
              onClick={onEnableDemo}
            >
              一键试用演示沙箱
            </button>
          )}
        </div>
      </section>
    );
  }

  return (
                                    <td key={c} className={typeof v === "number" ? "mono num" : undefined}>
                                      {text}
                                    </td>
                                  );
                                })}
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                  </>
                ) : null}
              </article>
            );
          })}
        </div>
      )}

      <section className="turn-card">
        <div className="turn-header">
          <div>
            <h2 className="turn-question">Pulse 主动指标异动监控</h2>
            <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 4 }}>
              周期对比超出阈值时自动触发 Why 多维归因与复算门禁，支持企微 / 飞书 / Webhook 推送。
            </div>
          </div>
          <button className="send-btn" onClick={handleRunPulse} disabled={runningPulse}>
            <Activity size={13} style={{ marginRight: 5, verticalAlign: "-2px" }} />
            {runningPulse ? "巡检中…" : "立即执行巡检"}
          </button>
        </div>

        <div className="pills-bar">
          <input
            aria-label="新监控规则名称"
            value={newRuleName}
            onChange={(e) => setNewRuleName(e.target.value)}
            placeholder="新监控规则名称（如：核心指标环比异动监控）"
            style={{
              flex: 1,
              minWidth: 180,
              border: "1px solid var(--border)",
              background: "var(--surface)",
              color: "var(--text)",
              borderRadius: 8,
              padding: "6px 10px",
              fontSize: 12.5,
            }}
          />
          <label className="pill">
            <span style={{ color: "var(--text-muted)" }}>指标</span>
            <select value={newMetric} onChange={(e) => setNewMetric(e.target.value)}>
              {additiveMetrics.map((m) => (
                <option key={m.name} value={m.name}>
                  {m.label} ({m.name})
                </option>
              ))}
            </select>
          </label>
          <label className="pill">
            <span style={{ color: "var(--text-muted)" }}>方向</span>
            <select
              value={newDirection}
              onChange={(e) => setNewDirection(e.target.value as PulseRuleItem["direction"])}
            >
              <option value="any">双向波动</option>
              <option value="drop">仅下跌告警</option>
              <option value="spike">仅飙升告警</option>
            </select>
          </label>
          <label className="pill">
            <span style={{ color: "var(--text-muted)" }}>阈值</span>
            <input
              type="number"
              value={newThreshold}
              onChange={(e) => setNewThreshold(e.target.value)}
              style={{ width: 46, border: "none", background: "transparent", color: "var(--text)", textAlign: "right" }}
            />
            <span style={{ color: "var(--text-muted)" }}>%</span>
          </label>
          <div className="pill" role="group" aria-label="规则对比基期">
            <span style={{ color: "var(--text-muted)" }}>基期</span>
            <input type="date" aria-label="规则基期开始" value={baseStart} onChange={(e) => setBaseStart(e.target.value)} />
            <span>~</span>
            <input type="date" aria-label="规则基期结束" value={baseEnd} onChange={(e) => setBaseEnd(e.target.value)} />
          </div>
          <div className="pill" role="group" aria-label="规则对比本期">
            <span style={{ color: "var(--text-muted)" }}>本期</span>
            <input type="date" aria-label="规则本期开始" value={currStart} onChange={(e) => setCurrStart(e.target.value)} />
            <span>~</span>
            <input type="date" aria-label="规则本期结束" value={currEnd} onChange={(e) => setCurrEnd(e.target.value)} />
          </div>
          <button className="icon-btn" onClick={handleAddRule}>
            <Bell size={12} /> 添加规则
          </button>
        </div>

        <div className="pills-bar" style={{ justifyContent: "space-between", marginBottom: 12 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap", fontSize: 12 }}>
            <Clock size={13} color="var(--text-muted)" />
            <strong>后台定时巡检：</strong>
            <span className={`badge ${scheduler?.enabled ? "governed" : "exploratory"}`} style={{ cursor: "default" }}>
              {scheduler?.enabled ? "运行中" : "已暂停"}
            </span>
            <label className="pill">
              <span style={{ color: "var(--text-muted)" }}>周期</span>
              <input
                type="number"
                min={1}
                value={intervalMinutes}
                onChange={(e) => setIntervalMinutes(e.target.value)}
                style={{ width: 42, border: "none", background: "transparent", color: "var(--text)", textAlign: "right" }}
              />
              <span style={{ color: "var(--text-muted)" }}>分钟</span>
            </label>
            <label className="pill">
              <span style={{ color: "var(--text-muted)" }}>推送通道</span>
              <select
                value={webhookChannel}
                onChange={(e) => setWebhookChannel(e.target.value as "generic" | "wecom" | "feishu")}
              >
                <option value="generic">通用 Webhook</option>
                <option value="wecom">企业微信机器人</option>
                <option value="feishu">飞书机器人</option>
              </select>
            </label>
            <input
              aria-label="Webhook 推送地址"
              value={webhookUrl}
              onChange={(e) => setWebhookUrl(e.target.value)}
              placeholder="可选：Webhook URL（留空仅保留站内记录）"
              className="mono"
              style={{
                minWidth: 210,
                border: "1px solid var(--border)",
                background: "var(--surface)",
                color: "var(--text)",
                borderRadius: 8,
                padding: "5px 9px",
                fontSize: 12,
              }}
            />
            {scheduler?.last_run_at && (
              <span className="mono" style={{ fontSize: 12, color: "var(--text-muted)" }}>
                上次巡检：{scheduler.last_run_at.slice(0, 19).replace("T", " ")}
              </span>
            )}
          </div>
          <button
            className="icon-btn"
            onClick={() => handleToggleScheduler(!(scheduler?.enabled ?? false))}
          >
            {scheduler?.enabled ? "暂停后台巡检" : "开启后台巡检"}
          </button>
        </div>

        <div className="config-list">
          {rules.map((rule) => (
            <div key={rule.id} className="config-row">
              <span>
                <strong>{rule.name}</strong> · 指标 <code className="mono">{rule.metric}</code> · 方向{" "}
                <span>{rule.direction === "drop" ? "下跌" : rule.direction === "spike" ? "飙升" : "双向"}</span> · 阈值 ±
                {(rule.threshold_pct * 100).toFixed(0)}%
              </span>
              <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                <span className="mono" style={{ color: "var(--text-muted)", fontSize: 12 }}>
                  {rule.base_period.start}~{rule.base_period.end} vs {rule.current_period.start}~
                  {rule.current_period.end}
                </span>
                <button
                  className="pill-remove"
                  title="删除监控规则"
                  aria-label={`删除监控规则 ${rule.name}`}
                  onClick={() => setPendingDeleteRule(rule)}
                >
                  <Trash2 size={13} />
                </button>
              </div>
            </div>
          ))}
        </div>

        {alerts.length > 0 && (
          <div style={{ display: "flex", flexDirection: "column", gap: 10, marginTop: 14 }}>
            <div style={{ fontSize: 12, fontWeight: 600, color: "var(--text-muted)" }}>
              最近异动与巡检记录（共 {alerts.length} 条）
            </div>
            {alerts.map((al, idx) => (
              <div
                key={`${al.rule_id}-${al.evaluated_at}-${idx}`}
                style={{
                  border: "1px solid var(--border)",
                  borderRadius: 10,
                  padding: 12,
                  background: al.triggered ? "var(--accent-soft)" : "var(--governed-soft)",
                }}
              >
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                  <strong>
                    [{al.severity.toUpperCase()}] {al.rule_name}
                  </strong>
                  <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                    <span className="mono" style={{ fontSize: 12, color: "var(--text-muted)" }}>
                      {al.evaluated_at.slice(0, 19).replace("T", " ")}
                    </span>
                    {al.why_report?.all_claims_verified && (
                      <span className="badge governed">
                        <ShieldCheck size={12} /> ✓ 归因复算通过
                      </span>
                    )}
                  </div>
                </div>
                <div style={{ whiteSpace: "pre-wrap", fontSize: 12.5, lineHeight: 1.6, marginTop: 8 }}>
                  {al.markdown_brief
                    .split("\n")
                    .filter((line) => !line.startsWith("### "))
                    .map((line) => line.replace(/^-\s*/, "• ").replace(/`/g, "").replace(/\*\*/g, ""))
                    .join("\n")}
                </div>
              </div>
            ))}
          </div>
        )}
      </section>
      <ConfirmDialog
        open={pendingDeleteCard !== null}
        title="确认移除看板卡片"
        description={`确定从活看板中移除卡片「${pendingDeleteCard?.title || ""}」？可随时在问数台重新 Pin 固定。`}
        confirmLabel="移除卡片"
        danger
        onConfirm={handleConfirmDeleteCard}
        onCancel={() => setPendingDeleteCard(null)}
      />
      <ConfirmDialog
        open={pendingDeleteRule !== null}
        title="确认删除监控规则"
        description={`确定删除异动监控规则「${pendingDeleteRule?.name || ""}」？删除后将不再按该规则执行定时异动巡检。`}
        confirmLabel="删除规则"
        danger
        onConfirm={handleConfirmDeleteRule}
        onCancel={() => setPendingDeleteRule(null)}
      />
    </div>
  );
}
