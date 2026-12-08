import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { EmbedApp } from "./components/EmbedApp";
import { ErrorBoundary } from "./components/ErrorBoundary";
import "./styles.css";

const isEmbed =
  window.location.pathname === "/embed" ||
  new URLSearchParams(window.location.search).get("embed") === "1";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ErrorBoundary>{isEmbed ? <EmbedApp /> : <App />}</ErrorBoundary>
  </StrictMode>,
);
