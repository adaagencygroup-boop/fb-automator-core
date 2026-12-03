"use client";

import React from "react";

export function LoginHeader() {
  return (
    <header className="flex items-center gap-3 shrink-0">
      {/* App Brand Logo */}
      <div className="flex items-center gap-3">
        <img
          src="/icons/app_logo_ada.png"
          alt=""
          width={32}
          height={32}
          className="w-8 h-8 shrink-0 object-contain"
        />
        <div className="flex items-center gap-1.5 font-heading font-bold text-sm text-slate-900 tracking-tight">
          <span>ADA Facebook Automator</span>
          <span className="w-1.5 h-1.5 rounded-full bg-[#245ff4]"></span>
        </div>
      </div>
    </header>
  );
}
