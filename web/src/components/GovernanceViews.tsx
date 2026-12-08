import { useEffect, useState } from "react";
import { RotateCcw } from "lucide-react";
import {
  dismissFeedback,
  fetchFeedback,
  fetchSemanticVersions,
  fetchSemanticYaml,
  promoteFeedback,
  rollbackSemanticVersion,
  saveSemanticYaml,
} from "../api";
import { ConfirmDialog } from "./ConfirmDialog";
import { notifyToast } from "./ToastHost";
import type { FeedbackItem, SemanticVersionItem } from "../types";

export function SemanticEditorView({ onDomainUpdated }: { onDomainUpdated: () => void }) {
  const [yamlText, setYamlText] = useState("");
  const [versions, setVersions] = useState<SemanticVersionItem[]>([]);
  const [msg, setMsg] = useState<string | null>(null);
  const [isError, setIsError] = useState(false);
  const [pendingRollbackId, setPendingRollbackId] = useState<number | null>(null);

  const loadAll = () => {
    fetchSemanticYaml()
      .then((res) => setYamlText(res.yaml_text))
      .catch((err: Error) => {
        setIsError(true);
        setMsg(err.message);
      });
    fetchSemanticVersions().then(setVersions).catch(() => { });
  };

  useEffect(() => {
    loadAll();
  }, []);

  const handleSave = async () => {
    setMsg(null);
    setIsError(false);
    try {
      const saved = await saveSemanticYaml(yamlText);
      setYamlText(saved.yaml_text);
      const okMsg = "已校验并热更新运行时语义模型，立即生效。";
      setMsg(okMsg);
      notifyToast({ ok: true, text: okMsg });
      loadAll();
      onDomainUpdated();
    } catch (err) {
      const errMsg = err instanceof Error ? err.message : "保存失败";
      setIsError(true);
      setMsg(errMsg);
      notifyToast({ ok: false, text: errMsg });
    }
  };

  const handleRollback = async (versionId: number) => {
    setMsg(null);
    setIsError(false);
    try {
      const res = await rollbackSemanticVersion(versionId);
      setYamlText(res.yaml_text);
      const okMsg = `已成功回滚至语义版本 #${versionId} 并热生效。`;
      setMsg(okMsg);
      notifyToast({ ok: true, text: okMsg });
      loadAll();
      onDomainUpdated();
    } catch (err) {
      const errMsg = err instanceof Error ? err.message : "回滚失败";
      setIsError(true);
      setMsg(errMsg);
      notifyToast({ ok: false, text: errMsg });
    }
  };

  return (
    <div className="turn-card">
      <div className="turn-header">
        <div>
          <h2 className="turn-question">双向语义模型编辑（YAML ↔ 运行时）</h2>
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

      <div style={{ marginTop: 14 }}>
        <strong style={{ fontSize: 13 }}>历史发布版本与一键回滚</strong>
        {versions.length === 0 ? (
          <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 6 }}>
            暂无历史发布版本，点击「校验并热更新」或在「数据接入」发布后将自动留存可回滚快照。
          </div>
        ) : (
          <div style={{ display: "flex", flexDirection: "column", gap: 6, marginTop: 8 }}>
            {versions.slice(0, 8).map((v) => (
              <div
                key={v.id}
                className="sql-block"
                style={{ display: "flex", justifyContent: "space-between", alignItems: "center", padding: "8px 12px" }}
              >
                <span>
                  <strong className="mono">#{v.id}</strong> · {v.note || "语义更新"}{" "}
                  <span className="mono" style={{ color: "var(--text-muted)", marginLeft: 8 }}>
                    {v.created_at.slice(0, 19).replace("T", " ")}
                  </span>
                </span>
                <button className="icon-btn" onClick={() => setPendingRollbackId(v.id)}>
                  <RotateCcw size={12} /> 回滚此版本
                </button>
              </div>
            ))}
          </div>
        )}
      </div>
      <ConfirmDialog
        open={pendingRollbackId !== null}
        title={`确认回滚至语义版本 #${pendingRollbackId ?? ""}`}
        description="回滚操作会用历史快照覆盖当前线上生效的 YAML 语义模型与指标口径，请确认后再执行。"
        confirmLabel="确认回滚"
        danger
        onConfirm={() => {
          const id = pendingRollbackId!;
          setPendingRollbackId(null);
          handleRollback(id);
        }}
        onCancel={() => setPendingRollbackId(null)}
      />
    </div>
  );
}

export function CalibrationQueueView() {
  const [items, setItems] = useState<FeedbackItem[]>([]);
  const [notice, setNotice] = useState<string | null>(null);

  const reload = () => {
    fetchFeedback().then(setItems).catch(() => { });
  };

  useEffect(() => {
    reload();
  }, []);

  const handlePromote = async (id: number) => {
    try {
      await promoteFeedback(id);
      const okMsg = `条目 #${id} 已批准并沉淀为黄金示例（RAG 立即生效）。`;
      setNotice(okMsg);
      notifyToast({ ok: true, text: okMsg });
      reload();
    } catch (err) {
      const errMsg = err instanceof Error ? err.message : "批准失败";
      setNotice(errMsg);
      notifyToast({ ok: false, text: errMsg });
    }
  };

  const handleDismiss = async (id: number) => {
    await dismissFeedback(id);
    notifyToast({ ok: true, text: `条目 #${id} 已忽略。` });
    reload();
  };

  return (
    <div className="turn-card">
      <div className="turn-header">
        <div>
          <h2 className="turn-question">点踩与口径校准队列</h2>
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
