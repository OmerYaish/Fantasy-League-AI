"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useId, useRef, useState } from "react";

import Icon from "@/components/ui/Icon";
import { accountView, loginPageHref } from "@/lib/auth";

import { useAuth } from "./AuthProvider";

/** Avatar from the Google profile when there is one; otherwise the name's first letter. */
function Avatar({ src, initial }: { src: string | null; initial: string }) {
  const [failed, setFailed] = useState(false);
  if (src && !failed) {
    return (
      // eslint-disable-next-line @next/next/no-img-element
      <img src={src} alt="" referrerPolicy="no-referrer" onError={() => setFailed(true)} className="h-8 w-8 rounded-full object-cover ring-1 ring-white/25" />
    );
  }
  return (
    <span aria-hidden className="flex h-8 w-8 items-center justify-center rounded-full bg-royal-600 text-sm font-extrabold text-white">
      {initial}
    </span>
  );
}

/** The account corner of the top bar: sign-in for guests, a small menu with sign-out for members. */
export default function AccountMenu() {
  const { state, logout } = useAuth();
  const pathname = usePathname();
  const [open, setOpen] = useState(false);
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const menuId = useId();
  const view = accountView(state);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    const onClick = (e: MouseEvent) => {
      if (root.current && !root.current.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("keydown", onKey);
    document.addEventListener("mousedown", onClick);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("mousedown", onClick);
    };
  }, [open]);

  if (view.kind === "loading") return <span aria-hidden className="skeleton h-8 w-8 rounded-full" />;

  if (view.kind === "sign-in") {
    if (pathname === "/login") return null;
    return (
      <Link href={loginPageHref(pathname)} className="btn btn-ghost min-h-9 border-white/25 px-3 py-1 text-sm hover:bg-white/10">
        <Icon name="users" className="h-4 w-4" />
        התחברות
      </Link>
    );
  }

  const onLogout = async () => {
    setBusy(true);
    const ok = await logout();
    setBusy(false);
    setFailed(!ok);
    if (ok) setOpen(false);
  };

  return (
    <div ref={root} className="relative">
      <button
        type="button"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={menuId}
        onClick={() => setOpen((o) => !o)}
        className="flex min-h-10 items-center gap-2 rounded-full py-1 pe-1 ps-1 transition-colors hover:bg-white/10 sm:pe-3"
      >
        <Avatar src={view.avatar} initial={view.initial} />
        <span className="hidden max-w-[10rem] truncate text-sm font-bold sm:inline">{view.name}</span>
        <span className="sr-only sm:hidden">{view.name}</span>
      </button>
      {open && (
        <div id={menuId} role="menu" aria-label="החשבון שלי" className="anim-fade absolute end-0 top-full z-40 mt-2 w-60 rounded-md border border-ink-600 bg-ink-850 p-2 shadow-[0_16px_40px_-12px_rgba(0,0,0,0.85)]">
          <div className="border-b border-ink-700 px-2 pb-2 pt-1">
            <p className="truncate text-sm font-bold">{view.name}</p>
            {state.status === "authenticated" && state.user.email && <p className="truncate text-xs text-ink-300">{state.user.email}</p>}
          </div>
          <button
            type="button"
            role="menuitem"
            onClick={onLogout}
            disabled={busy}
            className="mt-1 flex min-h-10 w-full items-center gap-2 rounded-sm px-2 text-sm font-semibold text-snow hover:bg-ink-800 disabled:opacity-60"
          >
            <Icon name="back" className="h-4 w-4 rotate-180" />
            {busy ? "מתנתק…" : "התנתקות"}
          </button>
          {failed && <p role="alert" className="px-2 pt-1 text-xs text-foul">ההתנתקות נכשלה. נסו שוב.</p>}
        </div>
      )}
    </div>
  );
}
