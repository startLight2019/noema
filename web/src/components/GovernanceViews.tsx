import { useEffect, useState } from "react";
import {
  dismissFeedback,
  fetchFeedback,
  fetchSemanticYaml,
  promoteFeedback,
  saveSemanticYaml,
} from "../api";
import type { FeedbackItem } from "../types";

export function SemanticEditorView({ onDomainUpdated }: { onDomainUpdated: () => void }) {
  const [yamlText, setYamlText] = useState("");
  const [msg, setMsg] = useState<string | null>(null);
  const [isError, setIsError] = useState(false);

  useEffect(() => {
    fetchSemanticYaml()
      .then((res) => setYamlText(res.yaml_text))
      .catch((err: Error) => {
        setIsError(true);
        setMsg(err.message);
      });
  }, []);

  const handleSave = async () => {
    setMsg(null);
    setIsError(false);
    try {
      const saved = await saveSemanticYaml(yamlText);
      setYamlText(saved.yaml_text);
      setMsg("已校验并热更新运行时语义模型，立即生效。");
      onDomainUpdated();
    } catch (err) {
      setIsError(true);
      setMsg(err instanceof Error ? err.message : "保存失败");
    }
  };

  return (
    <div className="turn-card">
      <div className="turn-header">
        <div>
          <div className="turn-question">双向语义模型编辑（YAML ↔ 运行时）</div>
          <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 4 }}>
            提交后经 Pydantic 与唯一性门禁实时校验并持久化，同时可直接导回 Git 仓。
          </div>
        </div>
        <button className="send-btn" onClick={handleSave}>
          校验并热更新
        </button>
      </div>

      {msg && (
        <div
          style={{
            padding: "8px 12px",
            borderRadius: 8,
            marginBottom: 12,
            fontSize: 13,
            background: isError ? "var(--accent-soft)" : "var(--governed-soft)",
            color: isError ? "var(--accent)" : "var(--governed)",
          }}
        >
          {msg}
        </div>
      )}

      <textarea
        className="yaml-editor"
        value={yamlText}
        onChange={(e) => setYamlText(e.target.value)}
        spellCheck={false}
      />
    </div>
  );
}

export function CalibrationQueueView() {
  const [items, setItems] = useState<FeedbackItem[]>([]);
  const [notice, setNotice] = useState<string | null>(null);

  const reload = () => {
    fetchFeedback().then(setItems).catch(() => {});
  };

  useEffect(() => {
    reload();
  }, []);

  const handlePromote = async (id: number) => {
    try {
      await promoteFeedback(id);
      setNotice(`条目 #${id} 已批准并沉淀为黄金示例（RAG 立即生效）。`);
      reload();
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "批准失败");
    }
  };

  const handleDismiss = async (id: number) => {
    await dismissFeedback(id);
    reload();
  };

  return (
    <div className="turn-card">
      <div className="turn-header">
        <div>
          <div className="turn-question">点踩与口径校准队列</div>
          <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 4 }}>
            将用户反馈的高频或纠偏问题一键沉淀为黄金示例（Golden Example），持续拉高命中率。
          </div>
        </div>
        <button className="icon-btn" onClick={reload}>
          刷新
        </button>
      </div>

      {notice && (
        <div
          style={{
            padding: "8px 12px",
            borderRadius: 8,
            marginBottom: 12,
            fontSize: 13,
            background: "var(--governed-soft)",
            color: "var(--governed)",
          }}
        >
          {notice}
        </div>
      )}

      {items.length === 0 ? (
        <div style={{ padding: 24, textAlign: "center", color: "var(--text-muted)", fontSize: 13 }}>
          暂无待校准条目；在任意问数卡片打开“证据抽屉”提交反馈即可进入此队列。
        </div>
      ) : (
        <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          {items.map((item) => (
            <div
              key={item.id}
              style={{
                padding: 12,
                borderRadius: 10,
                border: "1px solid var(--border)",
                background: "var(--bg)",
              }}
            >
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                <strong>
                  #{item.id} · {item.question}
                </strong>
                <span className={`badge ${item.status === "approved" ? "governed" : "exploratory"}`}>
                  {item.status}
                </span>
              </div>
              {item.note && (
                <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 4 }}>
                  备注：{item.note}
                </div>
              )}
              {item.sql && <pre className="sql-block mono">{item.sql}</pre>}
              {item.status === "pending" && (
                <div style={{ display: "flex", gap: 8, marginTop: 8 }}>
                  {item.contract && (
                    <button className="send-btn" onClick={() => handlePromote(item.id)}>
                      批准并沉淀为黄金示例
                    </button>
                  )}
                  <button className="icon-btn" onClick={() => handleDismiss(item.id)}>
                    忽略
                  </button>
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
