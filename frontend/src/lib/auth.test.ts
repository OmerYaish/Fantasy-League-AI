import { describe, expect, it, vi } from "vitest";

import { accountView, fetchSession, googleSignInHref, loginErrorMessage, loginPageHref, safeNext, signOut } from "./auth";

const user = { id: "u1", display_name: "Lionel Tester", email: "player@example.com", avatar_url: "https://lh3.googleusercontent.com/a/x" };

function respond(status: number, body?: unknown) {
  return vi.fn(async () => new Response(body === undefined ? null : JSON.stringify(body), { status }));
}

describe("login button", () => {
  it("starts the Google flow on this origin with a safe return page", () => {
    expect(googleSignInHref("/matches")).toBe("/api/auth/google/start?next=%2Fmatches");
    expect(googleSignInHref(null)).toBe("/api/auth/google/start?next=%2F");
  });

  it("never returns to an arbitrary destination", () => {
    for (const unsafe of ["https://evil.example.com", "//evil.example.com", "/admin", "javascript:alert(1)"]) {
      expect(safeNext(unsafe)).toBe("/");
      expect(googleSignInHref(unsafe)).toBe("/api/auth/google/start?next=%2F");
    }
    expect(loginPageHref("/rules")).toBe("/login?next=%2Frules");
    expect(loginPageHref("/")).toBe("/login");
  });
});

describe("current user loading", () => {
  it("is authenticated with a valid profile", async () => {
    const fetchImpl = respond(200, { user });
    expect(await fetchSession(fetchImpl)).toEqual({ status: "authenticated", user });
    expect(fetchImpl).toHaveBeenCalledWith("/api/auth/session", expect.objectContaining({ credentials: "same-origin", cache: "no-store" }));
  });

  it("is a guest when there is no session", async () => {
    expect(await fetchSession(respond(200, { user: null }))).toEqual({ status: "guest" });
  });

  it("is an error when the server fails or answers nonsense", async () => {
    expect(await fetchSession(respond(503, { detail: "x" }))).toEqual({ status: "error" });
    expect(await fetchSession(respond(200, { unexpected: true }))).toEqual({ status: "error" });
    expect(await fetchSession(respond(200, { user: { id: 5 } }))).toEqual({ status: "error" });
    expect(await fetchSession(vi.fn(async () => { throw new TypeError("offline"); }))).toEqual({ status: "error" });
  });
});

describe("navigation states", () => {
  it("shows sign-in for guests and errors, the account for members", () => {
    expect(accountView({ status: "loading" })).toEqual({ kind: "loading" });
    expect(accountView({ status: "guest" })).toEqual({ kind: "sign-in" });
    expect(accountView({ status: "error" })).toEqual({ kind: "sign-in" });
    expect(accountView({ status: "authenticated", user })).toEqual({ kind: "account", name: "Lionel Tester", avatar: user.avatar_url, initial: "L" });
    expect(accountView({ status: "authenticated", user: { ...user, display_name: "  ", avatar_url: null } })).toMatchObject({ name: "החשבון שלי", avatar: null });
  });
});

describe("logout", () => {
  it("posts to the logout endpoint and reports the result", async () => {
    const ok = respond(204);
    expect(await signOut(ok)).toBe(true);
    expect(ok).toHaveBeenCalledWith("/api/auth/logout", { method: "POST", credentials: "same-origin" });
    expect(await signOut(respond(403))).toBe(false);
    expect(await signOut(vi.fn(async () => { throw new TypeError("offline"); }))).toBe(false);
  });
});

describe("authentication errors", () => {
  it("maps callback error codes to Hebrew messages, unknown codes to a generic one", () => {
    expect(loginErrorMessage("cancelled")).toContain("בוטלה");
    expect(loginErrorMessage("unverified")).toContain("מאומתת");
    expect(loginErrorMessage("rate_limited")).toContain("יותר מדי");
    expect(loginErrorMessage("something-else")).toBe(loginErrorMessage("failed"));
    expect(loginErrorMessage(null)).toBeNull();
  });
});
