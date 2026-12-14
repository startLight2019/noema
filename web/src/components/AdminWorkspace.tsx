import { lazy, Suspense } from "react";
import type { DatasetMeta } from "../types";
import type { AdminSubTabKey } from "./CommandPalette";

const LazyStudioView = lazy(() => import("./StudioView").then((m) => ({ default: m.StudioView })));
const LazySemanticEditorView = lazy(() =>
  import("./GovernanceViews").then((m) => ({ default: m.SemanticEditorView })),
);
const LazyCalibrationQueueView = lazy(() =>
  import("./GovernanceViews").then((m) => ({ default: m.CalibrationQueueView })),
);
const LazyPolicyView = lazy(() => import("./PolicyView").then((m) => ({ default: m.PolicyView })));
const LazyModelConfigView = lazy(() =>
  import("./ModelConfigView").then((m) => ({ default: m.ModelConfigView })),
);
const LazyEmbedGeneratorView = lazy(() =>
  import("./EmbedGeneratorView").then((m) => ({ default: m.EmbedGeneratorView })),
);
const LazyAuditLogView = lazy(() =>
  import("./AuditLogView").then((m) => ({ default: m.AuditLogView })),
);
const LazyHarnessView = lazy(() => import("./HarnessView").then((m) => ({ default: m.HarnessView })));

const ADMIN_GROUPS = [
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
] as const;

interface Props {
  active: boolean;
  adminSubTab: AdminSubTabKey;
  studioMounted: boolean;
  studioBusyLabel: string | null;
  isDemoWorkspace: boolean;
  primaryDataset?: DatasetMeta;
  activeRole: string;
  onSelectSubTab: (sub: AdminSubTabKey) => void;
  onPublished: () => void;
  onGoAsk: () => void;
  onSelectRole: (roleId: string) => void;
  onBusyChange: (label: string | null) => void;
}

export function AdminWorkspace({
  active,
  adminSubTab,
  studioMounted,
  studioBusyLabel,
  isDemoWorkspace,
  primaryDataset,
  activeRole,
  onSelectSubTab,
  onPublished,
  onGoAsk,
  onSelectRole,
  onBusyChange,
}: Props) {
  return (
    <div style={{ display: active ? "block" : "none" }}>
      <div className="admin-workspace">
        <aside className="admin-sidebar" aria-label="数据治理导航">
          {ADMIN_GROUPS.map(({ group, items }) => (
            <div key={group} className="admin-group">
              <div className="admin-group-title">{group}</div>
              {items.map(([key, label]) => (
                <button
                  key={key}
                  type="button"
                  className={`admin-nav-btn ${adminSubTab === key ? "active" : ""}`}
                  onClick={() => onSelectSubTab(key)}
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
          <Suspense fallback={<div className="status-banner">正在加载治理模块…</div>}>
            {studioMounted && (
              <div style={{ display: adminSubTab === "studio" ? "block" : "none" }}>
                <LazyStudioView
                  isDemoWorkspace={isDemoWorkspace}
                  onPublished={onPublished}
                  onGoAsk={onGoAsk}
                  onGoPolicies={() => onSelectSubTab("policies")}
                  onBusyChange={onBusyChange}
                />
              </div>
            )}
            {active && adminSubTab === "semantic" && <LazySemanticEditorView onDomainUpdated={onPublished} />}
            {active && adminSubTab === "policies" && (
              <LazyPolicyView
                dataset={primaryDataset}
                activeRole={activeRole}
                onSelectRole={onSelectRole}
                onRolesChanged={onPublished}
                onJumpToAsk={onGoAsk}
              />
            )}
            {active && adminSubTab === "models" && <LazyModelConfigView onModelsUpdated={onPublished} />}
            {active && adminSubTab === "embed" && <LazyEmbedGeneratorView />}
            {active && adminSubTab === "calibration" && <LazyCalibrationQueueView />}
            {active && adminSubTab === "audit" && <LazyAuditLogView />}
            {active && adminSubTab === "harness" && <LazyHarnessView />}
          </Suspense>
        </div>
      </div>
    </div>
  );
}
