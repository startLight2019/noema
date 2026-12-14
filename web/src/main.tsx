import { lazy, StrictMode, Suspense } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { ErrorBoundary } from "./components/ErrorBoundary";
import "./styles.css";

const LazyEmbedApp = lazy(() =>
  import("./components/EmbedApp").then((m) => ({ default: m.EmbedApp })),
);

const isEmbed =
  window.location.pathname === "/embed" ||
  new URLSearchParams(window.location.search).get("embed") === "1";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ErrorBoundary>
      {isEmbed ? (
        <Suspense fallback={<div className="status-banner" style={{ margin: 20 }}>正在加载嵌入视图…</div>}>
          <LazyEmbedApp />
        </Suspense>
      ) : (
        <App />
      )}
    </ErrorBoundary>
  </StrictMode>,
);
