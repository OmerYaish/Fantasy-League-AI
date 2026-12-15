import { describe, expect, it, vi } from "vitest";

import { googleSignInHref, loginPageHref } from "./auth";
import { INVITATION_KEY, invitationFromHash, invitationLink, readInvitation, saveInvitation } from "./leagueInvitation";

function storage() {
  const values = new Map<string, string>();
  return {
    getItem: (key: string) => values.get(key) ?? null,
    setItem: (key: string, value: string) => { values.set(key, value); },
    removeItem: (key: string) => { values.delete(key); },
  };
}

describe("private league invitation continuity", () => {
  it("keeps codes out of query strings and OAuth return paths", () => {
    const link = invitationLink("https://fantasy.example", "ab12-cd34 ef56");
    expect(link).toBe("https://fantasy.example/leagues#join=AB12CD34EF56");
    expect(new URL(link).search).toBe("");
    expect(loginPageHref("/leagues")).toBe("/login?next=%2Fleagues");
    expect(googleSignInHref("/leagues")).toBe("/api/auth/google/start?next=%2Fleagues");
    expect(googleSignInHref("/leagues#join=AB12CD34EF56")).toBe("/api/auth/google/start?next=%2F");
  });

  it("retains one normalized pending invitation across login and My Team without joining", () => {
    const browser = storage();
    const code = invitationFromHash("#join=ab12-cd34%20ef56");
    saveInvitation(browser, code!);
    expect(readInvitation(browser)).toBe("AB12CD34EF56");
    expect(readInvitation(browser)).toBe("AB12CD34EF56");
    expect(invitationFromHash("#unrelated=123")).toBeNull();
    browser.removeItem(INVITATION_KEY);
    expect(readInvitation(browser)).toBeNull();
  });

  it("does not erase a valid invitation when a malformed link is opened", () => {
    const browser = storage();
    saveInvitation(browser, "AB12CD34EF56");
    expect(() => invitationFromHash("#join=javascript:alert(1)")).toThrow();
    expect(() => saveInvitation(browser, "https://evil.example")).toThrow();
    expect(readInvitation(browser)).toBe("AB12CD34EF56");
  });

  it("surfaces blocked storage and corrupted invitations instead of pretending preservation", () => {
    const browser = storage();
    browser.setItem(INVITATION_KEY, "broken");
    expect(() => readInvitation(browser)).toThrow();
    expect(() => saveInvitation({ ...browser, setItem: vi.fn(() => { throw new Error("blocked"); }) }, "AB12CD34EF56")).toThrow("blocked");
  });
});
