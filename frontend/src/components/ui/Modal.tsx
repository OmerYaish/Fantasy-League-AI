"use client";

import { useEffect, useRef } from "react";

import Icon from "./Icon";

const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

/**
 * Centered modal dialog: darkened backdrop, close button, Escape and backdrop-click to close, focus
 * kept inside while open and returned to the opener afterwards, background scroll locked. The body
 * scrolls vertically when the content is taller than the viewport.
 */
export default function Modal({
  label,
  onClose,
  children,
  zIndex = 60,
}: {
  label: string;
  onClose: () => void;
  children: React.ReactNode;
  zIndex?: number;
}) {
  const panel = useRef<HTMLDivElement>(null);
  const close = useRef(onClose);
  useEffect(() => {
    close.current = onClose;
  }, [onClose]);

  useEffect(() => {
    const opener = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const { overflow } = document.body.style;
    document.body.style.overflow = "hidden";
    panel.current?.focus();

    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        close.current();
        return;
      }
      if (e.key !== "Tab" || !panel.current) return;
      const items = [...panel.current.querySelectorAll<HTMLElement>(FOCUSABLE)].filter((el) => el.offsetParent !== null);
      if (items.length === 0) {
        e.preventDefault();
        return;
      }
      const first = items[0];
      const last = items[items.length - 1];
      if (e.shiftKey && (document.activeElement === first || document.activeElement === panel.current)) {
        e.preventDefault();
        last.focus();
      } else if (!e.shiftKey && document.activeElement === last) {
        e.preventDefault();
        first.focus();
      }
    };
    // Capture phase, so an open modal handles Escape before a drawer underneath it.
    document.addEventListener("keydown", onKey, true);
    return () => {
      document.removeEventListener("keydown", onKey, true);
      document.body.style.overflow = overflow;
      opener?.focus();
    };
  }, []);

  return (
    <div className="fixed inset-0 flex items-center justify-center p-3 sm:p-6" style={{ zIndex }}>
      <div aria-hidden onClick={onClose} className="anim-fade absolute inset-0 bg-ink-950/85" />
      <div
        ref={panel}
        role="dialog"
        aria-modal="true"
        aria-label={label}
        tabIndex={-1}
        className="anim-pop relative flex max-h-[calc(100dvh-1.5rem)] w-full max-w-lg flex-col overflow-hidden rounded-lg border border-royal-700/60 bg-ink-900 shadow-[0_30px_80px_-20px_rgba(0,0,0,0.9)] outline-none sm:max-h-[calc(100dvh-3rem)]"
      >
        <button
          type="button"
          onClick={onClose}
          aria-label="סגירה"
          className="absolute end-3 top-3 z-10 flex h-10 w-10 items-center justify-center rounded-full bg-ink-950/70 text-white ring-1 ring-white/20 transition-colors hover:bg-ink-800"
        >
          <Icon name="close" className="h-5 w-5" />
        </button>
        <div className="overflow-y-auto overflow-x-hidden overscroll-contain">{children}</div>
      </div>
    </div>
  );
}
