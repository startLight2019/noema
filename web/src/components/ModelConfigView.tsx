import { useEffect, useState } from "react";
import { CheckCircle2, Cpu, Lock, Plus, Trash2 } from "lucide-react";
import {
  deleteLlmConfig,
  fetchLlmConfigs,
  saveLlmConfig,
  switchActiveModel,
  type LlmConfigItem,
} from "../api";
import { notifyToast } from "./ToastHost";

interface Props {
  onModelsUpdated: () => void;
}

export function ModelConfigView({ onModelsUpdated }: Props) {
  const [configs, setConfigs] = useState<LlmConfigItem[]>([]);
  const [mode, setMode] = useState<"llm" | "demo">("demo");
  const [activeModel, setActiveModel] = useState("");
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);

  const [name, setName] = useState("");
  const [baseUrl, setBaseUrl] = useState("");
  const [model, setModel] = useState("");
  const [apiKey, setApiKey] = useState("");
  const [testConnection, setTestConnection] = useState(true);
  const [activateOnSave, setActivateOnSave] = useState(true);

  const loadConfigs = async () => {
    setLoading(true);
    try {
      const res = await fetchLlmConfigs();
      setConfigs(res.configs);
      setMode(res.mode);
      setActiveModel(res.active_model);
    } catch (err) {
      notifyToast({ ok: false, text: err instanceof Error ? err.message : "加载模型配置失败" });
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadConfigs().catch(() => {});
  }, []);

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!baseUrl.trim() || !apiKey.trim() || !model.trim()) {
      notifyToast({ ok: false, text: "请填写完整的 Base URL、API Key 和模型名称。" });
      return;
    }
    setSaving(true);
    try {
      const res = await saveLlmConfig({
        name: name.trim() || undefined,
        base_url: baseUrl.trim(),
        api_key: apiKey.trim(),
        model: model.trim(),
        activate: activateOnSave,
        test_connection: testConnection,
      });
      setConfigs(res.configs);
      setMode(res.mode);
      setActiveModel(res.active_model);
      setName("");
      setApiKey("");
      setModel("");
      onModelsUpdated();
      notifyToast({
        ok: true,
        text: res.overridden_by_env
          ? `已保存模型「${model.trim()}」，但检测到配置文件（.env）存在同名模型，运行期将继续以配置文件优先。`
          : `已加密保存模型「${model.trim()}」，当前活跃模型：${res.active_model}。`,
      });
    } catch (err) {
      notifyToast({ ok: false, text: err instanceof Error ? err.message : "保存模型配置失败" });
    } finally {
      setSaving(false);
    }
  };

  const handleActivate = async (modelName: string) => {
    try {
      await switchActiveModel(modelName);
      await loadConfigs();
      onModelsUpdated();
      notifyToast({ ok: true, text: `已切换当前大模型为 ${modelName}。` });
    } catch (err) {
      notifyToast({ ok: false, text: err instanceof Error ? err.message : "切换模型失败" });
    }
  };

  const handleDelete = async (item: LlmConfigItem) => {
    try {
      const res = await deleteLlmConfig(item.id);
      setConfigs(res.configs);
      setMode(res.mode);
      setActiveModel(res.active_model);
      onModelsUpdated();
      notifyToast({
        ok: true,
        text:
          res.mode === "demo"
            ? `已删除模型「${item.model}」，当前暂无可用 LLM，已回退为演示规划器。`
            : `已删除模型「${item.model}」，当前活跃模型：${res.active_model}。`,
      });
    } catch (err) {
      notifyToast({ ok: false, text: err instanceof Error ? err.message : "删除失败" });
    }
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <section className="turn-card" style={{ marginBottom: 0 }}>
        <div className="turn-header">
          <div>
            <div className="turn-question" style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <Cpu size={16} /> 大模型接入与优先级管理（OpenAI 兼容）
            </div>
            <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 4 }}>
              配置文件（<code>.env</code>）中的模型优先级最高且不可在此删除；你可以在下方追加自定义 OpenAI 兼容模型，API Key 将加密保存在本地数据库。
            </div>
          </div>
          <span className={`badge ${mode === "llm" ? "governed" : "exploratory"}`}>
            {mode === "llm" ? `当前：${activeModel}` : "当前：未配置模型（演示模式）"}
          </span>
        </div>

        <form onSubmit={handleSave} style={{ display: "flex", flexDirection: "column", gap: 10, marginTop: 8 }}>
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1.5fr 1fr 1.2fr", gap: 8 }}>
            <input
              id="llm-name"
              name="llm_name"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="展示名称（可选）"
              style={{
                padding: "8px 10px",
                borderRadius: 8,
                border: "1px solid var(--border)",
                background: "var(--bg)",
                color: "var(--text)",
                fontSize: 12.5,
              }}
            />
            <input
              id="llm-base-url"
              name="llm_base_url"
              value={baseUrl}
              onChange={(e) => setBaseUrl(e.target.value)}
              placeholder="Base URL（如 https://api.deepseek.com/v1）"
              className="mono"
              style={{
                padding: "8px 10px",
                borderRadius: 8,
                border: "1px solid var(--border)",
                background: "var(--bg)",
                color: "var(--text)",
                fontSize: 12.5,
              }}
            />
            <input
              id="llm-model"
              name="llm_model"
              value={model}
              onChange={(e) => setModel(e.target.value)}
              placeholder="模型名（如 deepseek-chat）"
              className="mono"
              style={{
                padding: "8px 10px",
                borderRadius: 8,
                border: "1px solid var(--border)",
                background: "var(--bg)",
                color: "var(--text)",
                fontSize: 12.5,
              }}
            />
            <input
              id="llm-api-key"
              name="llm_api_key"
              type="password"
              value={apiKey}
              onChange={(e) => setApiKey(e.target.value)}
              placeholder="API Key（本地加密存储）"
              autoComplete="new-password"
              className="mono"
              style={{
                padding: "8px 10px",
                borderRadius: 8,
                border: "1px solid var(--border)",
                background: "var(--bg)",
                color: "var(--text)",
                fontSize: 12.5,
              }}
            />
          </div>

          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", flexWrap: "wrap", gap: 10 }}>
            <div style={{ display: "flex", alignItems: "center", gap: 16, fontSize: 12.5 }}>
              <label style={{ display: "inline-flex", alignItems: "center", gap: 6, cursor: "pointer" }}>
                <input
                  type="checkbox"
                  checked={testConnection}
                  onChange={(e) => setTestConnection(e.target.checked)}
                />
                保存前验证连通性
              </label>
              <label style={{ display: "inline-flex", alignItems: "center", gap: 6, cursor: "pointer" }}>
                <input
                  type="checkbox"
                  checked={activateOnSave}
                  onChange={(e) => setActivateOnSave(e.target.checked)}
                />
                保存后设为当前活跃模型
              </label>
            </div>
            <button type="submit" className="send-btn" disabled={saving} style={{ padding: "8px 16px", fontSize: 12.5 }}>
              <Plus size={13} style={{ marginRight: 5, verticalAlign: "-2px" }} />
              {saving ? "验证并保存中…" : testConnection ? "测试并追加模型" : "保存模型配置"}
            </button>
          </div>
        </form>
      </section>

      <section className="turn-card" style={{ marginBottom: 0 }}>
        <div className="turn-header">
          <div className="turn-question">已配置的模型清单（{configs.length}）</div>
          <span style={{ fontSize: 12, color: "var(--text-muted)" }}>
            支持同时保留配置文件模型与前端追加模型，并在顶栏随时热切换
          </span>
        </div>

        {loading ? (
          <div style={{ padding: 16, fontSize: 13, color: "var(--text-muted)" }}>加载模型清单中…</div>
        ) : configs.length === 0 ? (
          <div
            style={{
              padding: "20px 16px",
              borderRadius: 10,
              border: "1px dashed var(--border)",
              background: "var(--surface-subtle)",
              fontSize: 13,
              color: "var(--text-muted)",
              textAlign: "center",
            }}
          >
            暂未配置任何大模型：当前 <code>.env</code> 与本地存储均为空。请在上方表单填写 OpenAI 兼容接口地址、模型名称与 API Key 后保存启用。
          </div>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            {configs.map((item) => (
              <div
                key={item.id}
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: 12,
                  padding: "10px 12px",
                  borderRadius: 10,
                  border: item.is_active ? "1px solid var(--governed)" : "1px solid var(--border)",
                  background: item.is_active ? "var(--surface-subtle)" : "var(--bg)",
                }}
              >
                <div style={{ display: "flex", flexDirection: "column", gap: 3, minWidth: 0 }}>
                  <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                    <span className="mono" style={{ fontWeight: 600, fontSize: 13 }}>
                      {item.model}
                    </span>
                    {item.name && item.name !== item.model && (
                      <span style={{ fontSize: 12, color: "var(--text-muted)" }}>（{item.name}）</span>
                    )}
                    {item.source === "env" ? (
                      <span className="badge governed" style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
                        <Lock size={10} /> 配置文件 · 优先
                      </span>
                    ) : (
                      <span className="badge exploratory">界面自定义</span>
                    )}
                    {item.overridden_by_env && (
                      <span className="badge" style={{ background: "rgba(245, 158, 11, 0.14)", color: "#b45309" }}>
                        已被配置文件同名覆盖
                      </span>
                    )}
                    {item.is_active && (
                      <span className="badge governed" style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
                        <CheckCircle2 size={10} /> 当前活跃
                      </span>
                    )}
                  </div>
                  <div className="mono" style={{ fontSize: 11.5, color: "var(--text-muted)", overflow: "hidden", textOverflow: "ellipsis" }}>
                    {item.base_url}
                  </div>
                </div>

                <div style={{ display: "flex", alignItems: "center", gap: 8, flexShrink: 0 }}>
                  {!item.is_active && !item.overridden_by_env && (
                    <button
                      type="button"
                      className="icon-btn"
                      onClick={() => handleActivate(item.model)}
                    >
                      设为当前
                    </button>
                  )}
                  {!item.readonly && (
                    <button
                      type="button"
                      className="icon-btn"
                      aria-label={`删除 ${item.model}`}
                      onClick={() => handleDelete(item)}
                      style={{ color: "#b91c1c" }}
                    >
                      <Trash2 size={13} /> 删除
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
