import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";
import "./index.css";

function recordFailure(reason: unknown) {
  const message = reason instanceof Error ? reason.stack || reason.message : String(reason);
  void window.pywebview?.api?.log_ui_error?.(message.slice(0, 2000)).catch(() => {});
}
window.addEventListener("error", event => recordFailure(event.error || event.message));
window.addEventListener("unhandledrejection", event => recordFailure(event.reason));

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
