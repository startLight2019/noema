import { Zap } from "lucide-react";
import type { DatasetMeta, QueryContract } from "../types";

interface Props {
  contract: QueryContract;
  dataset: DatasetMeta;
  onChange: (next: QueryContract) => void;
}

export function QueryPills({ contract, dataset, onChange }: Props) {
  const activeMetric = contract.metrics[0] ?? dataset.metrics[0]?.name ?? "";
  const activeDim = contract.dimensions[0] ?? "";

  return (
    <div className="pills-bar">
      <span
        style={{
          display: "inline-flex",
          alignItems: "center",
          gap: 4,
          fontSize: 11,
          color: "var(--governed)",
          fontWeight: 600,
        }}
      >
        <Zap size={12} /> 免 LLM 胶囊直出
      </span>

      <label className="pill">
        <span style={{ color: "var(--text-muted)" }}>指标</span>
        <select
          value={activeMetric}
          onChange={(e) => {
            const metric = e.target.value;
            onChange({
              ...contract,
              metrics: [metric],
              order_by: [{ field: metric, direction: "desc" }],
            });
          }}
        >
          {dataset.metrics.map((m) => (
            <option key={m.name} value={m.name}>
              {m.label} ({m.name})
            </option>
          ))}
        </select>
      </label>

      <label className="pill">
        <span style={{ color: "var(--text-muted)" }}>维度</span>
        <select
          value={activeDim}
          onChange={(e) => {
            const dim = e.target.value;
            const dimMeta = dataset.dimensions.find((d) => d.name === dim);
            onChange({
              ...contract,
              dimensions: dim ? [dim] : [],
              time_grain:
                dimMeta && (dimMeta.type === "date" || dimMeta.type === "datetime")
                  ? contract.time_grain || "month"
                  : null,
              order_by: contract.order_by.filter(
                (o) => contract.metrics.includes(o.field) || o.field === dim,
              ),
            });
          }}
        >
          <option value="">不分组（总计）</option>
          {dataset.dimensions.map((d) => (
            <option key={d.name} value={d.name}>
              {d.aliases[0] || d.name}
            </option>
          ))}
        </select>
      </label>

      {activeDim === dataset.default_time_field && (
        <label className="pill">
          <span style={{ color: "var(--text-muted)" }}>粒度</span>
          <select
            value={contract.time_grain || "month"}
            onChange={(e) =>
              onChange({
                ...contract,
                time_grain: e.target.value as QueryContract["time_grain"],
              })
            }
          >
            <option value="day">按日</option>
            <option value="week">按周</option>
            <option value="month">按月</option>
            <option value="quarter">按季</option>
            <option value="year">按年</option>
          </select>
        </label>
      )}

      {contract.time_range && (
        <span className="pill">
          <span style={{ color: "var(--text-muted)" }}>时间</span>
          <span className="mono">
            {contract.time_range.start} ~ {contract.time_range.end}
          </span>
          <button
            className="pill-remove"
            title="移除时间范围"
            onClick={() => onChange({ ...contract, time_range: null })}
          >
            ×
          </button>
        </span>
      )}

      {contract.filters.map((f, idx) => (
        <span key={`${f.field}-${idx}`} className="pill">
          <span className="mono">
            {f.field} {f.op} {JSON.stringify(f.value)}
          </span>
          <button
            className="pill-remove"
            title="移除筛选"
            onClick={() =>
              onChange({
                ...contract,
                filters: contract.filters.filter((_, i) => i !== idx),
              })
            }
          >
            ×
          </button>
        </span>
      ))}

      <label className="pill">
        <span style={{ color: "var(--text-muted)" }}>条数</span>
        <select
          value={String(contract.limit)}
          onChange={(e) => onChange({ ...contract, limit: Number(e.target.value) })}
        >
          <option value="5">5</option>
          <option value="10">10</option>
          <option value="50">50</option>
          <option value="500">500</option>
        </select>
      </label>
    </div>
  );
}
