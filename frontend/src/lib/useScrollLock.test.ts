import { describe, expect, it } from "vitest";

import { acquireScrollLock, type ScrollLockTarget } from "./useScrollLock";

const page = (scrollable = true): ScrollLockTarget => ({
  root: { style: { scrollbarGutter: "" }, scrollHeight: scrollable ? 1600 : 700, clientHeight: 800 },
  body: { style: { overflow: "" } },
});

describe("page scroll lock", () => {
  it("locks while held and restores exactly what was there", () => {
    const doc = page();
    const release = acquireScrollLock(doc);
    expect(doc.body.style.overflow).toBe("hidden");
    expect(doc.root.style.scrollbarGutter).toBe("stable"); // no jump when the scrollbar goes
    release();
    expect(doc.body.style).toEqual({ overflow: "" });
    expect(doc.root.style).toEqual({ scrollbarGutter: "" });
  });

  it("reserves no gutter on a page without a scrollbar", () => {
    const doc = page(false);
    const release = acquireScrollLock(doc);
    expect(doc.root.style.scrollbarGutter).toBe("");
    release();
  });

  it("a modal over the drawer: closing the modal keeps the page locked, closing the drawer unlocks it", () => {
    const doc = page();
    const drawer = acquireScrollLock(doc);
    const modal = acquireScrollLock(doc);
    modal();
    expect(doc.body.style.overflow).toBe("hidden");
    drawer();
    expect(doc.body.style.overflow).toBe("");
  });

  it("both closed together, the drawer first (choosing a player in the details over the panel): unlocked", () => {
    const doc = page();
    const drawer = acquireScrollLock(doc);
    const modal = acquireScrollLock(doc);
    drawer();
    expect(doc.body.style.overflow).toBe("hidden"); // the modal still holds it
    modal();
    expect(doc.body.style.overflow).toBe("");
    expect(doc.root.style.scrollbarGutter).toBe("");
  });

  it("ignores a second release of the same hold, and reopening works", () => {
    const doc = page();
    const first = acquireScrollLock(doc);
    const other = acquireScrollLock(doc);
    first();
    first(); // must not release the other hold
    expect(doc.body.style.overflow).toBe("hidden");
    other();
    const again = acquireScrollLock(doc);
    expect(doc.body.style.overflow).toBe("hidden");
    again();
    expect(doc.body.style.overflow).toBe("");
  });
});
