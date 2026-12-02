"use client";

import { useEffect } from "react";

import Icon from "@/components/ui/Icon";

/** Beside the content on desktop; a bottom sheet over the page on mobile. */
export default function DetailsPanel({
  onClose,
  label = "פרטי שחקן",
  children,
}: {
  onClose: () => void;
  label?: string;
  children: React.ReactNode;
}) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <>
      <div aria-hidden onClick={onClose} className="anim-fade fixed inset-0 z-40 bg-ink-950/75 lg:hidden" />
      <aside
        role="dialog"
        aria-label={label}
        className="anim-sheet fixed inset-x-0 bottom-0 z-50 max-h-[88vh] overflow-y-auto rounded-t-lg border-t border-ink-500 bg-ink-900 px-4 pb-[calc(1rem+env(safe-area-inset-bottom))] pt-2 lg:sticky lg:top-24 lg:z-0 lg:max-h-[calc(100vh-7rem)] lg:rounded-md lg:border lg:border-ink-700 lg:bg-ink-850 lg:p-4"
      >
        <div aria-hidden className="mx-auto mb-2 h-1 w-10 rounded-full bg-ink-500 lg:hidden" />
        <div className="mb-2 flex justify-end">
          <button type="button" onClick={onClose} className="btn btn-ghost min-h-9 px-3 py-1 text-sm">
            <Icon name="close" className="h-4 w-4" />
            סגירה
          </button>
        </div>
        {children}
      </aside>
    </>
  );
}
