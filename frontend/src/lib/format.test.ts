import { describe, expect, it } from "vitest";

import { formatPrice } from "./format";

// The visible text is wrapped in a right-to-left isolate so "מ׳" renders to the left of the number.
const shown = (n: number) => `⁧${n} מ׳⁩`;

describe("formatPrice", () => {
  it("rounds millions to whole numbers for display", () => {
    expect(formatPrice(10_000_000)).toBe(shown(10));
    expect(formatPrice(8_500_000)).toBe(shown(9));
    expect(formatPrice(6_000_000)).toBe(shown(6));
    expect(formatPrice(4_400_000)).toBe(shown(4));
  });

  it("never shows a negative zero and keeps an em dash for missing prices", () => {
    expect(formatPrice(-400_000)).toBe(shown(0));
    expect(formatPrice(-1_500_000)).toBe(shown(-1));
    expect(formatPrice(null)).toBe("—");
    expect(formatPrice(undefined)).toBe("—");
  });
});
