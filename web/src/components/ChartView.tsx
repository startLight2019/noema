import { useEffect, useMemo, useRef, useState } from "react";
import * as echarts from "echarts/core";
import { BarChart, FunnelChart, LineChart, PieChart } from "echarts/charts";
import { GridComponent, LegendComponent, TooltipComponent } from "echarts/components";
import { CanvasRenderer } from "echarts/renderers";
import type { DatasetMeta } from "../types";

echarts.use([
  BarChart,
  LineChart,
  PieChart,
  FunnelChart,
  GridComponent,
  TooltipComponent,
  LegendComponent,
  CanvasRenderer,
]);

interface Props {
  columns: string[];
  rows: Record<string, unknown>[];
  dark: boolean;
  dataset?: DatasetMeta;
  question?: string;
  compact?: boolean;
  onDrill?: (mode: "filter" | "breakdown", labelValue: string) => void;
}

const PAGE_SIZE = 10;
const TIME_LABEL_RE = /date|time|month|week|quarter|year|日期|月份|星期|周|季度|年份/;

function looksLikeTimeColumn(col: string, rows: Record<string, unknown>[]): boolean {
  if (TIME_LABEL_RE.test(col.toLowerCase())) return true;
  const sample = String(rows[0]?.[col] ?? "");
  return /^\d{4}[-/Q]/.test(sample) || /^\d{4}年/.test(sample);
}

type ChartMode = "bar" | "barh" | "funnel" | "line" | "pie";

function recommendChartMode(
  rows: Record<string, unknown>[],
  labelCol: string,
  numericCols: string[],
  question: string,
): ChartMode {
  const q = question || "";
  if (rows.length > 1 && numericCols.length >= 1 && looksLikeTimeColumn(labelCol, rows)) {
    return "line";
  }
  if (rows.length > 1 && /趋势|走势|环比|同比|按月|按日|按周/.test(q)) {
    return "line";
  }
  const singleMetric = numericCols.length === 1;
  if (singleMetric && /漏斗|转化/.test(q) && rows.length >= 2 && rows.length <= 8) {
    return "funnel";
  }
  if (singleMetric && /占比|构成|份额|比例|结构/.test(q)) {
    return "pie";
  }
  if (singleMetric && rows.length >= 2 && rows.length <= 6) {
    return "pie";
  }
  if (singleMetric && rows.length > 6 && /排名|排行|top|前\d+/.test(q.toLowerCase())) {
    return "barh";
  }
  return "bar";
}

function getColumnDisplayLabel(col: string, dataset?: DatasetMeta): string {
  if (!dataset) return col;
  const m = dataset.metrics.find((item) => item.name === col);
  if (m) return m.label || col;
  const d = dataset.dimensions.find((item) => item.name === col);
  if (d) return d.aliases[0] || d.name;
  return col;
}

function getColumnGlossaryTip(col: string, dataset?: DatasetMeta): { label?: string; tip?: string } {
  if (!dataset) return {};
  const m = dataset.metrics.find((item) => item.name === col);
  if (m) {
    const aliases = m.aliases.length > 0 ? ` · 别名：${m.aliases.join("、")}` : "";
    const unit = m.unit ? ` · 单位：${m.unit}` : "";
    return {
      label: m.label,
      tip: `指标：${m.label} (${m.name})\n聚合公式：${m.expression}\n性质：${m.additive ? "可累加" : "不可加/比率"}${unit}${aliases}`,
    };
  }
  const d = dataset.dimensions.find((item) => item.name === col);
  if (d) {
    const title = d.aliases[0] || d.name;
    const aliases = d.aliases.length > 0 ? `\n别名：${d.aliases.join("、")}` : "";
    return {
      label: title !== d.name ? title : undefined,
      tip: `维度：${title} (${d.name})\n物理列：${d.column} · 类型：${d.type}${aliases}`,
    };
  }
  return {};
}

function isFiniteNum(val: unknown): boolean {
  if (val === null || val === undefined || val === "" || typeof val === "boolean") {
    return false;
  }
  return Number.isFinite(Number(val));
}

type DisplayMode = "bar" | "barh" | "funnel" | "line" | "pie" | "table";

const MODE_LABELS: Record<DisplayMode, string> = {
  bar: "柱状图",
  barh: "条形图",
  funnel: "漏斗图",
  line: "折线图",
  pie: "占比图",
  table: "数据表",
};

export function ChartView({
  columns,
  rows,
  dark,
  dataset,
  question,
  compact = false,
  onDrill,
}: Props) {
  const [mode, setMode] = useState<DisplayMode>("bar");
  const modeTouchedRef = useRef(false);
  const [selectedLabel, setSelectedLabel] = useState<string | null>(null);
  const [sortCol, setSortCol] = useState<string | null>(null);
  const [sortDir, setSortDir] = useState<"asc" | "desc">("desc");
  const [page, setPage] = useState(0);
  const [openGlossaryCol, setOpenGlossaryCol] = useState<string | null>(null);
  const [showInlineTable, setShowInlineTable] = useState(false);
  const chartRef = useRef<HTMLDivElement | null>(null);
  const instanceRef = useRef<ReturnType<typeof echarts.init> | null>(null);
  const onDrillRef = useRef(onDrill);
  onDrillRef.current = onDrill;

  const labelCol = columns[0];
  const numericCols = useMemo(
    () =>
      columns.filter((col, idx) => {
        if (idx === 0) return false;
        return rows.some((r) => isFiniteNum(r[col]));
      }),
    [columns, rows],
  );

  const allNullOrEmpty =
    rows.length === 0 ||
    (rows.length === 1 &&
      columns.every((col) => rows[0][col] === null || rows[0][col] === undefined || rows[0][col] === ""));

  const isScalarKpi =
    !allNullOrEmpty &&
    rows.length === 1 &&
    numericCols.length === 0 &&
    columns.some((col) => isFiniteNum(rows[0][col]));

  const availableModes = useMemo<DisplayMode[]>(() => {
    const base: DisplayMode[] = ["bar", "line"];
    const singleMetric = numericCols.length === 1;
    if (!compact && singleMetric && rows.length >= 2) {
      base.push("barh");
    }
    if (singleMetric && rows.length >= 2 && rows.length <= 12) {
      base.push("pie");
    }
    if (
      !compact &&
      singleMetric &&
      rows.length >= 2 &&
      rows.length <= 8 &&
      /漏斗|转化|阶段|步骤|流程/.test(question || "")
    ) {
      base.push("funnel");
    }
    base.push("table");
    return base;
  }, [compact, numericCols.length, rows.length, question]);

  useEffect(() => {
    setSelectedLabel(null);
    setSortCol(null);
    setPage(0);
    setOpenGlossaryCol(null);
    setShowInlineTable(false);
    if (!modeTouchedRef.current && numericCols.length > 0 && !isScalarKpi) {
      const rec = recommendChartMode(rows, labelCol, numericCols, question || "");
      setMode(availableModes.includes(rec) ? rec : availableModes[0]);
    } else if (!availableModes.includes(mode)) {
      setMode(availableModes[0]);
    }
  }, [columns, rows, labelCol, numericCols, question, isScalarKpi, availableModes, mode]);

  const sortedRows = useMemo(() => {
    if (!sortCol) return rows;
    return rows.slice().sort((a, b) => {
      const va = a[sortCol];
      const vb = b[sortCol];
      const na = isFiniteNum(va) ? Number(va) : null;
      const nb = isFiniteNum(vb) ? Number(vb) : null;
      const cmp =
        na !== null && nb !== null
          ? na - nb
          : String(va ?? "").localeCompare(String(vb ?? ""), "zh-CN");
      return sortDir === "asc" ? cmp : -cmp;
    });
  }, [rows, sortCol, sortDir]);

  const totalPages = Math.max(1, Math.ceil(sortedRows.length / PAGE_SIZE));
  const pagedRows = useMemo(
    () => sortedRows.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE),
    [sortedRows, page],
  );

  useEffect(() => {
    if (
      mode === "table" ||
      allNullOrEmpty ||
      isScalarKpi ||
      !chartRef.current ||
      !labelCol ||
      numericCols.length === 0
    ) {
      instanceRef.current = null;
      return;
    }
    const instance = echarts.init(chartRef.current);
    instanceRef.current = instance;
    const accent = dark ? "#e06b49" : "#c44d2d";
    const secondary = dark ? "#3bb092" : "#1f6f5b";
    const textColor = dark ? "#9e9688" : "#6c665b";
    const splitColor = dark ? "#2a2720" : "#ece8df";

    if (mode === "pie") {
      const valCol = numericCols[0];
      const seriesLabel = getColumnDisplayLabel(valCol, dataset);
      instance.setOption({
        tooltip: { trigger: "item", formatter: "{b}: {c} ({d}%)" },
        legend: {
          type: "scroll",
          bottom: 0,
          textStyle: { color: textColor, fontSize: 12 },
        },
        series: [
          {
            name: seriesLabel,
            type: "pie",
            radius: ["42%", "70%"],
            center: ["50%", "45%"],
            label: { color: textColor, fontSize: 11, formatter: "{b}: {d}%" },
            data: rows.slice(0, 12).map((r) => ({
              name: String(r[labelCol] ?? ""),
              value: isFiniteNum(r[valCol]) ? Math.max(0, Number(r[valCol])) : 0,
            })),
          },
        ],
      });
    } else if (mode === "barh") {
      const valCol = numericCols[0];
      const seriesLabel = getColumnDisplayLabel(valCol, dataset);
      const chartRows = rows.slice(0, 12);
      instance.setOption({
        tooltip: { trigger: "axis" },
        grid: { left: 14, right: 24, top: 24, bottom: 16, containLabel: true },
        xAxis: {
          type: "value",
          axisLabel: { color: textColor, fontSize: 11 },
          splitLine: { lineStyle: { color: splitColor } },
        },
        yAxis: {
          type: "category",
          inverse: true,
          data: chartRows.map((r) => String(r[labelCol] ?? "")),
          axisLabel: { color: textColor, fontSize: 12 },
          axisLine: { lineStyle: { color: splitColor } },
        },
        series: [
          {
            name: seriesLabel,
            type: "bar",
            barMaxWidth: 22,
            cursor: onDrillRef.current ? "pointer" : "default",
            itemStyle: {
              color: accent,
              borderRadius: [0, 5, 5, 0],
            },
            data: chartRows.map((r) => (isFiniteNum(r[valCol]) ? Number(r[valCol]) : 0)),
            label: { show: true, position: "right", color: textColor, fontSize: 11 },
          },
        ],
      });
    } else if (mode === "funnel") {
      const valCol = numericCols[0];
      const seriesLabel = getColumnDisplayLabel(valCol, dataset);
      let prevVal: number | null = null;
      const funnelData = rows.slice(0, 8).map((r) => {
        const val = isFiniteNum(r[valCol]) ? Math.max(0, Number(r[valCol])) : 0;
        const conversion =
          prevVal !== null && prevVal > 0 ? `（转化 ${((val / prevVal) * 100).toFixed(1)}%）` : "";
        prevVal = val;
        return { name: `${r[labelCol] ?? ""}${conversion}`, value: val };
      });
      instance.setOption({
        tooltip: { trigger: "item", formatter: "{b}: {c}" },
        series: [
          {
            name: seriesLabel,
            type: "funnel",
            left: "10%",
            width: "80%",
            top: 24,
            bottom: 16,
            sort: "descending",
            gap: 2,
            label: { color: textColor, fontSize: 11, position: "inside" },
            itemStyle: { borderColor: splitColor, borderWidth: 1 },
            data: funnelData,
          },
        ],
      });
    } else {
      const plottedCols = numericCols.slice(0, 2);
      const maxBySeries = plottedCols.map((col) =>
        Math.max(1, ...rows.map((r) => (isFiniteNum(r[col]) ? Math.abs(Number(r[col])) : 0))),
      );
      const useDualAxis =
        plottedCols.length === 2 &&
        (maxBySeries[0] / maxBySeries[1] >= 4 || maxBySeries[1] / maxBySeries[0] >= 4);

      instance.setOption({
        tooltip: { trigger: "axis" },
        legend: {
          top: 0,
          textStyle: { color: textColor, fontSize: 12 },
        },
        grid: { left: 14, right: useDualAxis ? 14 : 18, top: 38, bottom: 16, containLabel: true },
        xAxis: {
          type: "category",
          data: rows.map((r) => String(r[labelCol] ?? "")),
          axisLabel: { color: textColor, fontSize: 12 },
          axisLine: { lineStyle: { color: splitColor } },
        },
        yAxis: useDualAxis
          ? plottedCols.map((col, idx) => ({
              type: "value",
              name: getColumnDisplayLabel(col, dataset),
              nameTextStyle: { color: textColor, fontSize: 11 },
              axisLabel: { color: textColor, fontSize: 11 },
              splitLine: { show: idx === 0, lineStyle: { color: splitColor } },
            }))
          : {
              type: "value",
              axisLabel: { color: textColor, fontSize: 11 },
              splitLine: { lineStyle: { color: splitColor } },
            },
        series: plottedCols.map((col, idx) => ({
          name: getColumnDisplayLabel(col, dataset),
          type: useDualAxis && idx === 1 ? "line" : mode,
          yAxisIndex: useDualAxis ? idx : 0,
          smooth: mode === "line" || (useDualAxis && idx === 1),
          barMaxWidth: 38,
          symbolSize: 8,
          cursor: onDrillRef.current ? "pointer" : "default",
          itemStyle: {
            color: idx === 0 ? accent : secondary,
            borderRadius: mode === "bar" && !(useDualAxis && idx === 1) ? [5, 5, 0, 0] : 0,
          },
          data: rows.map((r) => (isFiniteNum(r[col]) ? Number(r[col]) : 0)),
        })),
      });
    }

    instance.on("click", (params: { name?: string }) => {
      if (params?.name) {
        setSelectedLabel(String(params.name));
      }
    });

    const onResize = () => instance.resize();
    window.addEventListener("resize", onResize);
    let observer: ResizeObserver | null = null;
    if (typeof ResizeObserver !== "undefined" && chartRef.current) {
      observer = new ResizeObserver(() => instance.resize());
      observer.observe(chartRef.current);
    }
    return () => {
      window.removeEventListener("resize", onResize);
      observer?.disconnect();
      instanceRef.current = null;
      if (!instance.isDisposed()) {
        instance.dispose();
      }
    };
  }, [columns, rows, mode, dark, labelCol, numericCols, allNullOrEmpty, isScalarKpi, dataset]);

  if (allNullOrEmpty) {
    return (
      <div
        style={{
          padding: "16px 18px",
          borderRadius: 12,
          border: "1px dashed var(--border)",
          background: "var(--surface-subtle)",
          fontSize: 13,
          color: "var(--text-muted)",
        }}
      >
        当前筛选或时间范围内暂无匹配数据，可在上方胶囊中移除筛选条件 / 时间范围，或换个时间区间重试。
      </div>
    );
  }

  if (isScalarKpi) {
    const row = rows[0];
    return (
      <div className="why-kpi-grid" style={{ marginBottom: 0 }}>
        {columns.map((col) => {
          const rawVal = row[col];
          const display = isFiniteNum(rawVal)
            ? Number(rawVal).toLocaleString("zh-CN", { maximumFractionDigits: 2 })
            : String(rawVal ?? "—");
          return (
            <div key={col} className="why-kpi-item">
              <div style={{ fontSize: 12, color: "var(--text-muted)" }}>
                {getColumnDisplayLabel(col, dataset)}
              </div>
              <div className="mono" style={{ fontSize: 22, fontWeight: 700, marginTop: 4 }}>
                {display}
              </div>
            </div>
          );
        })}
      </div>
    );
  }

  const renderDataTable = () => (
    <div style={{ overflowX: "auto" }}>
      {openGlossaryCol && (() => {
        const activeTip = getColumnGlossaryTip(openGlossaryCol, dataset);
        if (!activeTip.tip) return null;
        return (
          <div className="glossary-tip-popover" role="region" aria-label={`字段 ${openGlossaryCol} 口径说明`}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 10 }}>
              <div style={{ whiteSpace: "pre-line" }}>{activeTip.tip}</div>
              <button
                type="button"
                className="icon-btn"
                onClick={() => setOpenGlossaryCol(null)}
              >
                收起
              </button>
            </div>
          </div>
        );
      })()}
      <table className="data-table">
        <thead>
          <tr>
            {columns.map((col) => {
              const meta = getColumnGlossaryTip(col, dataset);
              const isNum = numericCols.includes(col);
              const ariaSort: "ascending" | "descending" | "none" =
                sortCol === col ? (sortDir === "desc" ? "descending" : "ascending") : "none";
              return (
                <th key={col} className={isNum ? "num" : undefined} aria-sort={ariaSort}>
                  <button
                    type="button"
                    className="th-sort-btn"
                    onClick={() => {
                      if (sortCol === col) {
                        setSortDir((d) => (d === "desc" ? "asc" : "desc"));
                      } else {
                        setSortCol(col);
                        setSortDir("desc");
                      }
                      setPage(0);
                    }}
                    title="点击按此列排序"
                  >
                    <span>{meta.label ? `${meta.label} (${col})` : col}</span>
                    {sortCol === col && <span>{sortDir === "desc" ? "↓" : "↑"}</span>}
                  </button>
                  {meta.tip && (
                    <button
                      type="button"
                      className="glossary-tip-btn"
                      aria-expanded={openGlossaryCol === col}
                      aria-label={`查看 ${meta.label || col} 口径说明`}
                      title={meta.tip}
                      onClick={() => setOpenGlossaryCol((cur) => (cur === col ? null : col))}
                    >
                      口径ⓘ
                    </button>
                  )}
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          {pagedRows.map((row, idx) => (
            <tr key={idx}>
              {columns.map((col, colIdx) => {
                const val = row[col];
                const canSelect = colIdx === 0 && onDrill && numericCols.length > 0 && val !== null;
                const displayVal =
                  typeof val === "number"
                    ? val.toLocaleString("zh-CN", {
                        maximumFractionDigits: Math.abs(val) > 0 && Math.abs(val) < 1 ? 4 : 2,
                      })
                    : String(val ?? "");
                return (
                  <td
                    key={col}
                    className={numericCols.includes(col) || typeof val === "number" ? "mono num" : undefined}
                  >
                    {canSelect ? (
                      <button
                        className="icon-btn"
                        style={{
                          padding: "2px 8px",
                          borderColor:
                            selectedLabel === String(val) ? "var(--accent)" : "transparent",
                          color: selectedLabel === String(val) ? "var(--accent)" : "var(--text)",
                          fontWeight: 600,
                        }}
                        onClick={() => setSelectedLabel(String(val))}
                        title="点击选中并下钻"
                      >
                        {displayVal}
                      </button>
                    ) : (
                      displayVal
                    )}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
      {sortedRows.length > PAGE_SIZE && (
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            marginTop: 10,
            fontSize: 12,
            color: "var(--text-muted)",
          }}
        >
          <span>
            共 {sortedRows.length} 条 · 第 {page + 1} / {totalPages} 页
          </span>
          <div style={{ display: "flex", gap: 6 }}>
            <button
              className="icon-btn"
              disabled={page === 0}
              onClick={() => setPage((p) => Math.max(0, p - 1))}
            >
              上一页
            </button>
            <button
              className="icon-btn"
              disabled={page + 1 >= totalPages}
              onClick={() => setPage((p) => Math.min(totalPages - 1, p + 1))}
            >
              下一页
            </button>
          </div>
        </div>
      )}
    </div>
  );

  return (
    <div>
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          flexWrap: "wrap",
          gap: 8,
          marginBottom: 8,
        }}
      >
        <div style={{ fontSize: 12, color: "var(--text-muted)" }}>
          {selectedLabel && onDrill ? (
            <div
              style={{
                display: "inline-flex",
                alignItems: "center",
                flexWrap: "wrap",
                gap: 6,
                padding: "4px 8px",
                borderRadius: 8,
                background: "var(--accent-soft)",
              }}
            >
              <span>
                已选中 <strong style={{ color: "var(--text)" }}>{selectedLabel}</strong>：
              </span>
              <button
                className="icon-btn"
                style={{ borderColor: "var(--accent)", color: "var(--accent)", fontWeight: 600 }}
                onClick={() => {
                  onDrill("breakdown", selectedLabel);
                  setSelectedLabel(null);
                }}
              >
                拆解 {selectedLabel} 子维度
              </button>
              <button
                className="icon-btn"
                onClick={() => {
                  onDrill("filter", selectedLabel);
                  setSelectedLabel(null);
                }}
              >
                只看 {selectedLabel}
              </button>
              <button className="pill-remove" title="取消选中" onClick={() => setSelectedLabel(null)}>
                ×
              </button>
            </div>
          ) : !compact && onDrill && numericCols.length > 0 ? (
            <span>点击图表柱子或表格首列可免 LLM 秒级下钻</span>
          ) : null}
        </div>

        <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
          <div className="chart-mode-group" role="group" aria-label="图表展示形式">
            {availableModes.map((m) => (
              <button
                key={m}
                type="button"
                className={`chart-mode-btn ${mode === m ? "active" : ""}`}
                aria-pressed={mode === m}
                onClick={() => { modeTouchedRef.current = true; setMode(m); }}
              >
                {MODE_LABELS[m]}
              </button>
            ))}
          </div>
          {!compact && mode !== "table" && numericCols.length > 0 && (
            <>
              <button
                type="button"
                className="icon-btn"
                aria-expanded={showInlineTable}
                style={showInlineTable ? { borderColor: "var(--governed)", color: "var(--governed)" } : undefined}
                onClick={() => setShowInlineTable((v) => !v)}
              >
                明细 ({rows.length})
              </button>
              <button
                type="button"
                className="icon-btn"
                onClick={() => {
                  if (!instanceRef.current) return;
                  const url = instanceRef.current.getDataURL({
                    type: "png",
                    pixelRatio: 2,
                    backgroundColor: dark ? "#1b1a17" : "#ffffff",
                  });
                  const a = document.createElement("a");
                  a.href = url;
                  a.download = "noema_chart.png";
                  a.click();
                }}
              >
                存为 PNG
              </button>
            </>
          )}
        </div>
      </div>

      {mode !== "table" && numericCols.length > 0 ? (
        <>
          <div
            key="chart-view-echarts"
            ref={chartRef}
            style={{ width: "100%", height: compact ? 186 : 248 }}
          />
          {!compact && showInlineTable && (
            <div style={{ marginTop: 12, paddingTop: 10, borderTop: "1px solid var(--border)" }}>
              {renderDataTable()}
            </div>
          )}
        </>
      ) : (
        <div key="chart-view-table">{renderDataTable()}</div>
      )}
    </div>
  );
}

export default ChartView;
