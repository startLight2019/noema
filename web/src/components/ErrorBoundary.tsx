import { Component, type ErrorInfo, type ReactNode } from "react";

interface Props {
  children: ReactNode;
}

interface State {
  error: Error | null;
}

export class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("Noema UI caught render error:", error, info.componentStack);
  }

  render() {
    if (this.state.error) {
      return (
        <div
          style={{
            maxWidth: 680,
            margin: "64px auto",
            padding: 24,
            borderRadius: 16,
            border: "1px solid var(--border)",
            background: "var(--surface)",
          }}
        >
          <h2 style={{ margin: "0 0 8px", fontFamily: "var(--font-display)" }}>
            界面渲染发生异常
          </h2>
          <p style={{ margin: "0 0 12px", fontSize: 13, color: "var(--text-muted)" }}>
            页面未能正常显示，错误信息已保留如下。可点击下方按钮恢复界面或反馈给研发排查。
          </p>
          <pre className="sql-block mono" style={{ marginBottom: 14 }}>
            {this.state.error.message}
          </pre>
          <button
            className="send-btn"
            onClick={() => {
              this.setState({ error: null });
              window.location.reload();
            }}
          >
            重新加载界面
          </button>
        </div>
      );
    }
    return this.props.children;
  }
}
