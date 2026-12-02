import { useEffect, useState } from "react";
import { Activity, Bell, Clock, RefreshCw, ShieldCheck, Trash2, TrendingUp } from "lucide-react";
import {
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
import type { BoardCardLive, DatasetMeta, PulseAlertItem, PulseRuleItem, PulseSchedulerStatus } from "../types";

interface Props {
  dataset: DatasetMeta | undefined;
  onJumpToWhy: () => void;
}

export function BentoBoard({ dataset, onJumpToWhy }: Props) {
  const [cards, setCards] = useState<BoardCardLive[]>([]);
  const [rules, setRules] = useState<PulseRuleItem[]>([]);
  const [alerts, setAlerts] = useState<PulseAlertItem[]>([]);
  const [scheduler, setScheduler] = useState<PulseSchedulerStatus | null>(null);
  const [intervalMinutes, setIntervalMinutes] = useState("5");
  const [loadingBoard, setLoadingBoard] = useState(false);
  const [runningPulse, setRunningPulse] = useState(false);
  const [newRuleName, setNewRuleName] = useState("");
  const [newThreshold, setNewThreshold] = useState("15");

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
    reload().catch(() => {});
  }, []);

  const handleRunPulse = async () => {
    setRunningPulse(true);
    try {
      const res = await runPulseCheck({});
      setAlerts(res.alerts);
      const [hist, sched] = await Promise.all([fetchPulseAlerts(20), fetchPulseScheduler()]);
      if (hist.length > 0) setAlerts(hist);
      setScheduler(sched);
    } finally {
      setRunningPulse(false);
    }
  };

  const handleToggleScheduler = async (nextEnabled: boolean) => {
    const mins = Math.max(1, Number(intervalMinutes || "5"));
    const next = await configurePulseScheduler({
      enabled: nextEnabled,
      interval_seconds: mins * 60,
    });
    setScheduler(next);
  };

  const handleAddRule = async () => {
    if (!dataset || !newRuleName.trim()) return;
    const additiveMetric = dataset.metrics.find((m) => m.additive)?.name || dataset.metrics[0]?.name || "gmv";
    const pct = Math.max(0.01, Number(newThreshold || "15") / 100);
    const isFresh = dataset.name === "sale_detail";
    await createPulseRule({
      id: `pulse-${Date.now().toString(36)}`,
      name: newRuleName.trim(),
      dataset: dataset.name,
      metric: additiveMetric,
      base_period: isFresh
        ? { start: "2026-09-01", end: "2026-09-30" }
        : { start: "2026-01-01", end: "2026-02-28" },
      current_period: isFresh
        ? { start: "2026-10-01", end: "2026-10-31" }
        : { start: "2026-03-01", end: "2026-04-30" },
      threshold_pct: pct,
      direction: "any",
    });
    setNewRuleName("");
    await reload();
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
      <section className="turn-card">
        <div className="turn-header">
          <div>
            <div className="turn-question">Bento 网格活看板</div>
            <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 4 }}>
              每个卡片均由治理契约驱动并受当前用户行权限保护，刷新即刻重算实时数据。
            </div>
          </div>
          <button className="icon-btn" onClick={() => reload()} disabled={loadingBoard}>
            <RefreshCw size={13} /> {loadingBoard ? "刷新中…" : "实时刷新"}
          </button>
        </div>

        {cards.length === 0 ? (
          <div style={{ padding: 24, textAlign: "center", color: "var(--text-muted)", fontSize: 13 }}>
            暂无已固定卡片。在“问数台”任意治理卡片右上角点击 <strong>Pin 到活看板</strong> 即可收藏。
          </div>
        ) : (
          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fit, minmax(290px, 1fr))",
              gap: 12,
            }}
          >
            {cards.map((card) => (
              <div
                key={card.id}
                style={{
                  border: "1px solid var(--border)",
                  borderRadius: 12,
                  padding: 14,
                  background: "var(--bg)",
                }}
              >
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
                  <strong style={{ fontSize: 13 }}>{card.title}</strong>
                  <div style={{ display: "flex", gap: 6 }}>
                    <button className="icon-btn" title="根因调查" onClick={onJumpToWhy}>
                      <TrendingUp size={12} />
                    </button>
                    <button
                      className="icon-btn"
                      title="移除"
                      onClick={async () => {
                        await deleteBoardCard(card.id);
                        await reload();
                      }}
                    >
                      <Trash2 size={12} />
                    </button>
                  </div>
                </div>

                {card.error ? (
                  <div style={{ marginTop: 8, fontSize: 12, color: "var(--accent)" }}>{card.error}</div>
                ) : card.execution ? (
                  <div style={{ marginTop: 10, overflowX: "auto" }}>
                    <table className="data-table" style={{ fontSize: 12 }}>
                      <thead>
                        <tr>
                          {card.execution.columns.map((c) => (
                            <th key={c}>{c}</th>
                          ))}
                        </tr>
                      </thead>
                      <tbody>
                        {card.execution.rows.slice(0, 5).map((r, idx) => (
                          <tr key={idx}>
                            {card.execution?.columns.map((c) => {
                              const v = r[c];
                              const text =
                                typeof v === "number"
                                  ? v.toLocaleString("zh-CN", { maximumFractionDigits: 2 })
                                  : String(v ?? "");
                              return (
                                <td key={c} className={typeof v === "number" ? "mono" : undefined}>
                                  {text}
                                </td>
                              );
                            })}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : null}
              </div>
            ))}
          </div>
        )}
      </section>

      <section className="turn-card">
        <div className="turn-header">
          <div>
            <div className="turn-question">Pulse 主动指标异动监控</div>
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
            value={newRuleName}
            onChange={(e) => setNewRuleName(e.target.value)}
            placeholder="新监控规则名称（如：大客户波动监控）"
            style={{
              flex: 1,
              minWidth: 200,
              border: "1px solid var(--border)",
              background: "var(--surface)",
              color: "var(--text)",
              borderRadius: 8,
              padding: "6px 10px",
              fontSize: 12,
            }}
          />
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
            {scheduler?.last_run_at && (
              <span className="mono" style={{ fontSize: 11, color: "var(--text-muted)" }}>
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

        <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
          {rules.map((rule) => (
            <div
              key={rule.id}
              className="sql-block"
              style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 10 }}
            >
              <span>
                <strong>{rule.name}</strong> · 指标 <code className="mono">{rule.metric}</code> · 阈值 ±
                {(rule.threshold_pct * 100).toFixed(0)}%
              </span>
              <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                <span className="mono" style={{ color: "var(--text-muted)" }}>
                  {rule.base_period.start}~{rule.base_period.end} vs {rule.current_period.start}~
                  {rule.current_period.end}
                </span>
                <button
                  className="pill-remove"
                  title="删除监控规则"
                  onClick={async () => {
                    await deletePulseRule(rule.id);
                    await reload();
                  }}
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
                    <span className="mono" style={{ fontSize: 11, color: "var(--text-muted)" }}>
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
    </div>
  );
}
