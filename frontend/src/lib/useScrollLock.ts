"use client";

import { useEffect } from "react";

/** The parts of the document the lock touches (a plain object in tests). */
export interface ScrollLockTarget {
  root: { style: { scrollbarGutter: string }; scrollHeight: number; clientHeight: number };
  body: { style: { overflow: string } };
}

let holders = 0;
let saved: { overflow: string; scrollbarGutter: string } | null = null;

/**
 * Takes one hold on the page's scroll lock and returns its release. The first hold turns the document's own
 * scroll off (keeping the position, and the scrollbar's gutter when the page has one, so nothing moves); the
 * last release restores exactly what was there. Counted, so overlays that close together or in any order
 * (a modal over the drawer, both unmounted by one selection) never leave the page locked or unlock it early.
 */
export function acquireScrollLock(target: ScrollLockTarget): () => void {
  if (holders === 0) {
    saved = { overflow: target.body.style.overflow, scrollbarGutter: target.root.style.scrollbarGutter };
    if (target.root.scrollHeight > target.root.clientHeight) target.root.style.scrollbarGutter = "stable";
    target.body.style.overflow = "hidden";
  }
  holders += 1;
  let released = false;
  return () => {
    if (released) return;
    released = true;
    holders -= 1;
    if (holders === 0 && saved) {
      target.body.style.overflow = saved.overflow;
      target.root.style.scrollbarGutter = saved.scrollbarGutter;
      saved = null;
    }
  };
}

/**
 * Keeps the page behind an open drawer or modal from scrolling while the overlay is mounted. The overlay's own
 * content scrolls in its own container with `overscroll-behavior: contain`, so reaching its top or bottom does
 * not hand the scroll to the page either.
 */
export function useScrollLock(): void {
  useEffect(() => acquireScrollLock({ root: document.documentElement, body: document.body }), []);
}
