import { useEffect, useState } from "react";
import { Plus, Shield, Trash2 } from "lucide-react";
import { deleteRolePolicy, fetchRoles, saveRolePolicy } from "../api";
import { ConfirmDialog } from "./ConfirmDialog";
import { notifyToast } from "./ToastHost";
import type { ColumnMaskItem, DatasetMeta, RolePolicyItem, RowPolicyItem } from "../types";

interface Props {
  dataset: DatasetMeta | undefined;
  activeRole: string;
  onSelectRole: (roleId: string) => void;
  onRolesChanged: () => void;
  onJumpToAsk: () => void;
}

export function PolicyView({ dataset, activeRole, onSelectRole, onRolesChanged, onJumpToAsk }: Props) {
  const [roles, setRoles] = useState<RolePolicyItem[]>([]);
  const [editing, setEditing] = useState<RolePolicyItem | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [pendingDeleteRole, setPendingDeleteRole] = useState<RolePolicyItem | null>(null);

  const load = async () => {
    const list = await fetchRoles();
    setRoles(list);
    if (list.length > 0 && !editing) {
      setEditing(list[0]);
    }
  };

  useEffect(() => {
    load().catch(() => {});
  }, []);

  const handleSave = async () => {
    if (!editing) return;
    try {
      const saved = await saveRolePolicy(editing);
      const msg = `角色「${saved.display_name}」已保存，内核策略实时生效。`;
      setNotice(msg);
      notifyToast({
        ok: true,
        text: msg,
        actionLabel: "去问数台验证 →",
        onAction: () => {
          onSelectRole(saved.role_id);
          onJumpToAsk();
        },
      });
      await load();
      setEditing(saved);
      onRolesChanged();
    } catch (err) {
      const msg = err instanceof Error ? err.message : "保存失败";
      setNotice(msg);
      notifyToast({ ok: false, text: msg });
    }
  };

  const handleDelete = async (roleId: string) => {
    try {
      await deleteRolePolicy(roleId);
      const msg = `已删除角色 ${roleId}`;
      setNotice(msg);
      notifyToast({ ok: true, text: msg });
      if (activeRole === roleId) onSelectRole("ADMIN");
      setEditing(null);
      await load();
      onRolesChanged();
    } catch (err) {
      const msg = err instanceof Error ? err.message : "删除失败";
      setNotice(msg);
      notifyToast({ ok: false, text: msg });
    }
  };

  const handleNewRole = () => {
    const dsName = dataset?.name || "";
    setEditing({
      role_id: `CUSTOM_${Date.now().toString(36).toUpperCase()}`,
      display_name: "新建业务角色",
      description: "自定义数据集与行级权限策略",
      allowed_datasets: dsName ? [dsName] : [],
      allow_exploratory_sql: false,
      row_policies: [],
      column_masks: [],
      builtin: false,
    });
  };

  const dsName = dataset?.name || "";

  return (
    <>
      <div className="policy-grid">
      <aside className="turn-card" style={{ marginBottom: 0 }}>
        <div className="turn-header" style={{ marginBottom: 6 }}>
          <strong style={{ fontSize: 14 }}>权限角色列表</strong>
          <button className="icon-btn" onClick={handleNewRole}>
            <Plus size={12} /> 新建
          </button>
        </div>
        <div style={{ fontSize: 12, color: "var(--text-muted)", marginBottom: 10 }}>
          新建或修改的角色会实时同步到顶部「视角」切换器
        </div>
        <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
          {roles.map((r) => (
            <button
              key={r.role_id}
              className={`role-list-item ${editing?.role_id === r.role_id ? "active" : ""}`}
              onClick={() => setEditing(r)}
            >
              <div style={{ fontWeight: 600, fontSize: 13 }}>{r.display_name}</div>
              <div className="mono" style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 2 }}>
                {r.role_id} {activeRole === r.role_id ? "· 当前视角" : ""}
              </div>
            </button>
          ))}
        </div>
      </aside>

      <section className="turn-card" style={{ marginBottom: 0 }}>
        {!editing ? (
          <div style={{ color: "var(--text-muted)", fontSize: 13 }}>请选择左侧角色或点击新建</div>
        ) : (
          <>
            <div className="turn-header" style={{ flexWrap: "wrap", gap: 12 }}>
              <div style={{ minWidth: 240, flex: 1 }}>
                <h2 className="turn-question">
                  <Shield size={15} style={{ verticalAlign: "-2px", marginRight: 6 }} />
                  内核四层权限策略：{editing.display_name}
                </h2>
                <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 4 }}>
                  策略由 <code className="mono">sqlglot</code> AST 与结果脱敏器强制执行，不依赖大模型记忆。
                </div>
              </div>
              <div style={{ display: "flex", gap: 8, flexShrink: 0 }}>
                <button
                  className="icon-btn"
                  onClick={() => {
                    onSelectRole(editing.role_id);
                    onJumpToAsk();
                  }}
                >
                  切此视角体验问数
                </button>
                {editing.role_id !== "ADMIN" && (
                  <button className="icon-btn danger" onClick={() => setPendingDeleteRole(editing)}>
                    <Trash2 size={12} /> 删除
                  </button>
                )}
                <button className="send-btn" onClick={handleSave}>
                  保存策略
                </button>
              </div>
            </div>

            {notice && <div className="status-banner ok">{notice}</div>}

            <div className="studio-dual-grid" style={{ marginBottom: 14 }}>
              <label className="studio-field">
                <span>显示名称</span>
                <input
                  value={editing.display_name}
                  onChange={(e) => setEditing({ ...editing, display_name: e.target.value })}
                />
              </label>
              <label className="studio-field">
                <span>说明</span>
                <input
                  value={editing.description}
                  onChange={(e) => setEditing({ ...editing, description: e.target.value })}
                />
              </label>
            </div>

            <div className="pills-bar" style={{ justifyContent: "space-between" }}>
              <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12 }}>
                <input
                  type="checkbox"
                  checked={editing.allowed_datasets === null}
                  onChange={(e) =>
                    setEditing({
                      ...editing,
                      allowed_datasets: e.target.checked ? null : [dsName],
                    })
                  }
                />
                授权全部数据集（取消勾选可限制仅允许：{dsName}，清空则触发 403 拦截）
              </label>
              <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 12 }}>
                <input
                  type="checkbox"
                  checked={editing.allow_exploratory_sql}
                  onChange={(e) => setEditing({ ...editing, allow_exploratory_sql: e.target.checked })}
                />
                允许自由 SQL 探索 (Track B)
              </label>
            </div>

            {editing.allowed_datasets !== null && (
              <label className="studio-field" style={{ marginBottom: 14 }}>
                <span>授权数据集白名单（逗号分隔，留空代表全部禁止）</span>
                <input
                  className="mono"
                  value={editing.allowed_datasets.join(",")}
                  onChange={(e) =>
                    setEditing({
                      ...editing,
                      allowed_datasets: e.target.value
                        .split(",")
                        .map((s) => s.trim())
                        .filter(Boolean),
                    })
                  }
                />
              </label>
            )}

            {dataset && dataset.dimensions.length > 0 && (
              <div style={{ marginBottom: 14 }}>
                <div style={{ fontSize: 12, color: "var(--text-muted)", marginBottom: 6 }}>
                  当前数据集可用物理字段参考（点击复制列名用于编写行权限或脱敏规则）：
                </div>
                <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
                  {dataset.dimensions.slice(0, 14).map((d) => (
                    <button
                      key={d.name}
                      type="button"
                      className="icon-btn"
                      title={
                        d.sample_values.length > 0
                          ? `样本值：${d.sample_values.slice(0, 3).join(" / ")}`
                          : d.aliases[0] || d.column
                      }
                      onClick={() => {
                        navigator.clipboard?.writeText(d.column).catch(() => {});
                        notifyToast({ ok: true, text: `已复制物理列名：${d.column}` });
                      }}
                    >
                      <span className="mono">{d.column}</span>
                      {d.aliases[0] && (
                        <span style={{ color: "var(--text-muted)" }}>({d.aliases[0]})</span>
                      )}
                    </button>
                  ))}
                </div>
              </div>
            )}

            <div style={{ marginBottom: 14 }}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 6 }}>
                <strong style={{ fontSize: 13 }}>行级权限（RLS 过滤表达式）</strong>
                <button
                  className="icon-btn"
                  onClick={() =>
                    setEditing({
                      ...editing,
                      row_policies: [...editing.row_policies, { dataset: dsName, expression: "1 = 1" }],
                    })
                  }
                >
                  + 添加行规则
                </button>
              </div>
              {editing.row_policies.length > 0 && (
                <div style={{ display: "flex", gap: 8, marginBottom: 4, fontSize: 12, color: "var(--text-muted)" }}>
                  <span style={{ width: 140 }}>数据集</span>
                  <span style={{ flex: 1 }}>SQL 行过滤条件（WHERE）</span>
                </div>
              )}
              {editing.row_policies.map((rp: RowPolicyItem, idx: number) => (
                <div key={idx} style={{ display: "flex", gap: 8, marginBottom: 6, flexWrap: "wrap" }}>
                  <input
                    className="field-input mono"
                    aria-label="行规则数据集"
                    value={rp.dataset}
                    onChange={(e) => {
                      const next = editing.row_policies.slice();
                      next[idx] = { ...rp, dataset: e.target.value };
                      setEditing({ ...editing, row_policies: next });
                    }}
                    style={{ width: 140, flex: "0 0 140px" }}
                  />
                  <input
                    className="field-input mono"
                    aria-label="行规则表达式"
                    value={rp.expression}
                    onChange={(e) => {
                      const next = editing.row_policies.slice();
                      next[idx] = { ...rp, expression: e.target.value };
                      setEditing({ ...editing, row_policies: next });
                    }}
                    style={{ flex: 1, minWidth: 180 }}
                  />
                  <button
                    className="icon-btn"
                    onClick={() =>
                      setEditing({
                        ...editing,
                        row_policies: editing.row_policies.filter((_, i) => i !== idx),
                      })
                    }
                  >
                    移除
                  </button>
                </div>
              ))}
            </div>

            <div>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 6 }}>
                <strong style={{ fontSize: 13 }}>列级脱敏规则（Column Masking）</strong>
                <button
                  className="icon-btn"
                  onClick={() =>
                    setEditing({
                      ...editing,
                      column_masks: [...editing.column_masks, { dataset: dsName, column: "phone", action: "mask_phone" }],
                    })
                  }
                >
                  + 添加脱敏列
                </button>
              </div>
              {editing.column_masks.length > 0 && (
                <div style={{ display: "flex", gap: 8, marginBottom: 4, fontSize: 12, color: "var(--text-muted)" }}>
                  <span style={{ width: 130 }}>数据集</span>
                  <span style={{ flex: 1 }}>物理列名</span>
                  <span style={{ width: 212 }}>脱敏策略</span>
                  <span style={{ width: 52 }} />
                </div>
              )}
              {editing.column_masks.map((cm: ColumnMaskItem, idx: number) => (
                <div key={idx} style={{ display: "flex", gap: 8, marginBottom: 6, flexWrap: "wrap" }}>
                  <input
                    className="field-input mono"
                    aria-label="脱敏数据集"
                    value={cm.dataset}
                    onChange={(e) => {
                      const next = editing.column_masks.slice();
                      next[idx] = { ...cm, dataset: e.target.value };
                      setEditing({ ...editing, column_masks: next });
                    }}
                    style={{ width: 130, flex: "0 0 130px" }}
                  />
                  <input
                    className="field-input mono"
                    aria-label="脱敏物理列名"
                    value={cm.column}
                    onChange={(e) => {
                      const next = editing.column_masks.slice();
                      next[idx] = { ...cm, column: e.target.value };
                      setEditing({ ...editing, column_masks: next });
                    }}
                    style={{ flex: 1, minWidth: 140 }}
                  />
                  <select
                    className="field-select"
                    aria-label="脱敏策略"
                    value={cm.action}
                    onChange={(e) => {
                      const next = editing.column_masks.slice();
                      next[idx] = { ...cm, action: e.target.value as ColumnMaskItem["action"] };
                      setEditing({ ...editing, column_masks: next });
                    }}
                    style={{ width: 212, flex: "0 0 212px" }}
                  >
                    <option value="hide">隐藏整列 (hide)</option>
                    <option value="mask_phone">手机号掩码 (mask_phone)</option>
                    <option value="hash">哈希脱敏 (hash)</option>
                  </select>
                  <button
                    className="icon-btn"
                    onClick={() =>
                      setEditing({
                        ...editing,
                        column_masks: editing.column_masks.filter((_, i) => i !== idx),
                      })
                    }
                  >
                    移除
                  </button>
                </div>
              ))}
            </div>
          </>
        )}
      </section>
      </div>
      <ConfirmDialog
        open={pendingDeleteRole !== null}
        title="确认删除权限角色"
        description={`确定永久删除角色「${pendingDeleteRole?.display_name || ""}（${pendingDeleteRole?.role_id || ""}）」？删除后已绑定该角色的对话与嵌入策略将失效。`}
        confirmLabel="删除角色"
        danger
        onConfirm={() => {
          const id = pendingDeleteRole!.role_id;
          setPendingDeleteRole(null);
          handleDelete(id);
        }}
        onCancel={() => setPendingDeleteRole(null)}
      />
    </>
  );
}
