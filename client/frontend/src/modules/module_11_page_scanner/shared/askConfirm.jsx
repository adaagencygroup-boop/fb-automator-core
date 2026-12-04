"use client";
import React from "react";
import { createRoot } from "react-dom/client";
import ConfirmDialog from "@/components/ui/confirm-dialog";
let pending = null;
export function askConfirm(options) {
  if (pending || typeof document === "undefined") return Promise.resolve(false);
  pending = new Promise((resolve) => {
    const host = document.createElement("div");
    document.body.appendChild(host);
    const root = createRoot(host);
    let done = false;
    const finish = (ok) => {
      if (done) return;
      done = true;
      pending = null;
      window.removeEventListener("popstate", cancel);
      resolve(ok);
      setTimeout(() => {
        root.unmount();
        host.remove();
      }, 0);
    };
    const cancel = () => finish(false);
    window.addEventListener("popstate", cancel);
    root.render(<ConfirmDialog {...options} isOpen onClose={cancel} onConfirm={() => finish(true)} />);
  });
  return pending;
}