"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { getGatewayHealth } from "../lib/api-client";
import { electronGetAppVersion, isElectron } from "../lib/electron-bridge";

const DEFAULT_VERSION = process.env.NEXT_PUBLIC_APP_VERSION ?? "unknown";

export function ShellFooter() {
  const [appVersion, setAppVersion] = useState<string>(DEFAULT_VERSION);
  const [runtimeStatus, setRuntimeStatus] = useState<"checking" | "online" | "offline">("checking");

  useEffect(() => {
    let active = true;
    if (isElectron()) {
      void electronGetAppVersion().then((version) => {
        if (active && version) setAppVersion(version);
      });
    }
    void getGatewayHealth()
      .then((health) => {
        if (!active) return;
        setRuntimeStatus(health.ok ? "online" : "offline");
      })
      .catch(() => {
        if (active) setRuntimeStatus("offline");
      });
    return () => {
      active = false;
    };
  }, []);

  return (
    <footer className="shell-footer" aria-label="Studio Console footer">
      <div className="shell-footer-meta">
        <span>theStudio Console v{appVersion}</span>
        <span className="shell-footer-dot" aria-hidden="true">·</span>
        <Link href="/health" className={`shell-footer-status ${runtimeStatus}`}>
          {runtimeStatus === "online"
            ? "Runtime connected"
            : runtimeStatus === "offline"
              ? "Runtime offline"
              : "Checking runtime…"}
        </Link>
      </div>
    </footer>
  );
}
