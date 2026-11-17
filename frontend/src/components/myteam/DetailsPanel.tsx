"use client";

import { useEffect } from "react";

/** Beside the pitch on desktop; a bottom sheet over the page on mobile. */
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
      <div aria-hidden onClick={onClose} className="fixed inset-0 z-40 bg-black/65 backdrop-blur-[2px] lg:hidden" />
      <aside
        role="dialog"
        aria-label={label}
        className="fixed inset-x-0 bottom-0 z-50 max-h-[88vh] overflow-y-auto rounded-t-3xl border border-white/10 bg-navy-900 p-4 shadow-2xl lg:sticky lg:top-20 lg:z-0 lg:max-h-[calc(100vh-6rem)] lg:rounded-3xl lg:bg-transparent lg:p-0 lg:shadow-none lg:border-0"
      >
        <div aria-hidden className="mx-auto mb-2 h-1.5 w-12 rounded-full bg-white/20 lg:hidden" />
        <div className="lg:panel lg:rounded-3xl lg:p-4">
          <div className="mb-1 flex justify-end">
            <button type="button" onClick={onClose} className="rounded-xl px-3 py-1 text-sm text-slate-300 hover:bg-white/10">
              סגירה ✕
            </button>
          </div>
          {children}
        </div>
      </aside>
    </>
  );
}
