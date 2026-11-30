import { useEffect, useRef, useState } from "react";
import * as echarts from "echarts";

interface Props {
  columns: string[];
  rows: Record<string, unknown>[];
  dark: boolean;
  onDrill?: (mode: "filter" | "breakdown", labelValue: string) => void;
}

export function ChartView({ columns, rows, dark, onDrill }: Props) {
  const [mode, setMode] = useState<"bar" | "line" | "table">("bar");
  const [selectedLabel, setSelectedLabel] = useState<string | null>(null);
  const chartRef = useRef<HTMLDivElement | null>(null);

  const labelCol = columns[0];
  const numericCols = columns.filter((col, idx) => {
    if (idx === 0) return false;
    return rows.some((r) => typeof r[col] === "number" || !Number.isNaN(Number(r[col])));
  });

  useEffect(() => {
    if (mode === "table" || !chartRef.current || !labelCol || numericCols.length === 0 || rows.length === 0) {
      return;
    }
    const instance = echarts.init(chartRef.current);
    const accent = dark ? "#e06b49" : "#c44d2d";
    const secondary = dark ? "#3bb092" : "#1f6f5b";
    const textColor = dark ? "#9e9688" : "#6c665b";
    const splitColor = dark ? "#2a2720" : "#ece8df";

    instance.setOption({
      tooltip: { trigger: "axis" },
      legend: {
        top: 0,
        textStyle: { color: textColor, fontSize: 12 },
      },
      grid: { left: 48, right: 20, top: 36, bottom: 28 },
      xAxis: {
        type: "category",
        data: rows.map((r) => String(r[labelCol] ?? "")),
        axisLabel: { color: textColor, fontSize: 12 },
        axisLine: { lineStyle: { color: splitColor } },
      },
      yAxis: {
        type: "value",
        axisLabel: { color: textColor, fontSize: 11 },
        splitLine: { lineStyle: { color: splitColor } },
      },
      series: numericCols.slice(0, 2).map((col, idx) => ({
        name: col,
        type: mode,
        smooth: mode === "line",
        barMaxWidth: 38,
        itemStyle: {
          color: idx === 0 ? accent : secondary,
          borderRadius: mode === "bar" ? [5, 5, 0, 0] : 0,
        },
        data: rows.map((r) => Number(r[col] ?? 0)),
      })),
    });

    instance.on("click", (params: { name?: string }) => {
      if (params?.name) {
        setSelectedLabel(String(params.name));
      }
    });

    const onResize = () => instance.resize();
    window.addEventListener("resize", onResize);
    return () => {
      window.removeEventListener("resize", onResize);
      instance.dispose();
    };
  }, [columns, rows, mode, dark, labelCol, numericCols]);

  return (
    <div>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, marginBottom: 8 }}>
        <div style={{ fontSize: 12, color: "var(--text-muted)" }}>
          {selectedLabel && onDrill ? (
            <div style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
              <span>已选中 <strong style={{ color: "var(--text)" }}>{selectedLabel}</strong>：</span>
              <button
                className="icon-btn"
                onClick={() => {
                  onDrill("filter", selectedLabel);
                  setSelectedLabel(null);
                }}
              >
                只看 {selectedLabel}
              </button>
              <button
                className="icon-btn"
                onClick={() => {
                  onDrill("breakdown", selectedLabel);
                  setSelectedLabel(null);
                }}
              >
                拆解 {selectedLabel} 子维度
              </button>
              <button className="pill-remove" onClick={() => setSelectedLabel(null)}>
                ×
              </button>
            </div>
          ) : (
            onDrill && mode !== "table" ? <span>点击图表柱子/数据点可下钻追问</span> : null
          )}
        </div>

        <div style={{ display: "flex", gap: 6 }}>
          {(["bar", "line", "table"] as const).map((m) => (
            <button
              key={m}
              className="icon-btn"
              style={{
                borderColor: mode === m ? "var(--accent)" : undefined,
                color: mode === m ? "var(--accent)" : undefined,
              }}
              onClick={() => setMode(m)}
            >
              {m === "bar" ? "柱状图" : m === "line" ? "折线图" : "数据表"}
            </button>
          ))}
        </div>
      </div>

      {mode !== "table" && numericCols.length > 0 && rows.length > 0 ? (
        <div ref={chartRef} style={{ width: "100%", height: 240 }} />
      ) : (
        <div style={{ overflowX: "auto" }}>
          <table className="data-table">
            <thead>
              <tr>
                {columns.map((col) => (
                  <th key={col}>{col}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.map((row, idx) => (
                <tr key={idx}>
                  {columns.map((col) => (
                    <td key={col} className={typeof row[col] === "number" ? "mono" : undefined}>
                      {String(row[col] ?? "")}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
