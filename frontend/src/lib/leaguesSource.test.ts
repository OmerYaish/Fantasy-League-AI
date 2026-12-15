import { describe, expect, it, vi } from "vitest";

import { LeagueApiError, leagueClient } from "./leaguesSource";

describe("private league HTTP client", () => {
  it("uses authenticated no-store reads and never sends an owner id", async () => {
    const fetch = vi.fn().mockResolvedValue(Response.json({ season_id: 77, leagues: [] }));
    const controller = new AbortController();
    expect(await leagueClient(fetch).mine(controller.signal)).toEqual({ season_id: 77, leagues: [] });
    expect(fetch).toHaveBeenCalledWith("/api/me/leagues", { credentials: "same-origin", cache: "no-store", signal: controller.signal });
  });

  it("normalizes creation and reuses the caller's idempotency key on retry", async () => {
    const fetch = vi.fn().mockRejectedValueOnce(new TypeError("disconnected")).mockResolvedValue(Response.json({ league: { id: "created" } }));
    const api = leagueClient(fetch);
    await expect(api.create("  ליגת  חברים ", " ", "stable-key")).rejects.toMatchObject({ status: null });
    await expect(api.create("  ליגת  חברים ", " ", "stable-key")).resolves.toEqual({ league: { id: "created" } });
    for (const [path, init] of fetch.mock.calls) {
      expect(path).toBe("/api/leagues");
      expect(init.headers["Idempotency-Key"]).toBe("stable-key");
      expect(JSON.parse(init.body)).toEqual({ name: "ליגת חברים", description: null });
    }
  });

  it("only sends normalized invitation codes on an explicit join call", async () => {
    const fetch = vi.fn().mockResolvedValue(Response.json({ league: { id: "joined" } }));
    const api = leagueClient(fetch);
    expect(fetch).not.toHaveBeenCalled();
    await api.join(" ab12-cd34 ef56 ");
    expect(fetch.mock.calls[0][0]).toBe("/api/leagues/join");
    expect(JSON.parse(fetch.mock.calls[0][1].body)).toEqual({ code: "AB12CD34EF56" });
  });

  it.each([
    [409, { detail: { code: "team_required", message: "שמרו קבוצה" } }, "team_required", "שמרו קבוצה"],
    [401, { detail: "Not authenticated" }, null, "יש להתחבר מחדש כדי להמשיך."],
    [422, { detail: [{ msg: "invalid" }] }, null, "בדקו את הפרטים שהזנתם."],
  ])("retains domain failures and safely handles framework errors (%s)", async (status, body, code, message) => {
    const api = leagueClient(vi.fn().mockResolvedValue(Response.json(body, { status })));
    await expect(api.join("AB12CD34EF56")).rejects.toMatchObject({ status, code, message });
  });

  it("handles non-JSON failures and malformed successful responses explicitly", async () => {
    const api = leagueClient(vi.fn().mockResolvedValueOnce(new Response("<html>error</html>", { status: 503 })).mockResolvedValueOnce(new Response("broken")));
    await expect(api.mine()).rejects.toBeInstanceOf(LeagueApiError);
    await expect(api.mine()).rejects.toMatchObject({ message: "השרת החזיר תשובה לא תקינה. נסו שוב." });
  });

  it("preserves cancellation rather than reporting a new error for an old session", async () => {
    const controller = new AbortController();
    controller.abort();
    const error = new DOMException("Aborted", "AbortError");
    const api = leagueClient(vi.fn().mockRejectedValue(error));
    await expect(api.mine(controller.signal)).rejects.toBe(error);
  });

  it("reads details and server-ranked standings without any mutation requests", async () => {
    const fetch = vi.fn().mockImplementation(() => Promise.resolve(Response.json({ entries: [] })));
    const api = leagueClient(fetch);
    await api.details("league-id");
    await api.standings("league-id");
    await api.standings("league-id", 802);
    expect(fetch.mock.calls.map(([url]) => url)).toEqual([
      "/api/leagues/league-id", "/api/leagues/league-id/standings", "/api/leagues/league-id/rounds/802/standings",
    ]);
    for (const [, init] of fetch.mock.calls) {
      expect(init.method).toBeUndefined();
      expect(init.cache).toBe("no-store");
      expect(init.credentials).toBe("same-origin");
    }
  });

  it("removes by membership id and handles empty successful leave/remove responses", async () => {
    const fetch = vi.fn().mockImplementation(() => Promise.resolve(new Response(null, { status: 204 })));
    const api = leagueClient(fetch);
    await expect(api.remove("league-id", "membership-id")).resolves.toBeUndefined();
    await expect(api.leave("league-id")).resolves.toBeUndefined();
    expect(fetch.mock.calls.map(([url, init]) => [url, init.method, init.body])).toEqual([
      ["/api/leagues/league-id/members/membership-id", "DELETE", undefined],
      ["/api/leagues/league-id/members/me", "DELETE", undefined],
    ]);
  });

  it("requests only the selected league membership, season and historical round without writes", async () => {
    const fetch = vi.fn().mockResolvedValue(Response.json({ round_id: 801 }));
    const controller = new AbortController();
    await leagueClient(fetch).squad("league/id", "member/id", 77, 801, controller.signal);
    expect(fetch).toHaveBeenCalledWith(
      "/api/leagues/league%2Fid/members/member%2Fid/rounds/801/squad?season_id=77",
      { credentials: "same-origin", cache: "no-store", signal: controller.signal },
    );
  });

  it.each([
    [423, "round_unlocked"], [404, "member_not_found"], [404, "squad_not_entered"], [503, "squad_unavailable"],
  ])("preserves historical squad denial %s / %s without a fallback request", async (status, code) => {
    const fetch = vi.fn().mockResolvedValue(Response.json({ detail: { code, message: "ההרכב אינו זמין" } }, { status }));
    await expect(leagueClient(fetch).squad("league", "member", 77, 801)).rejects.toMatchObject({ status, code });
    expect(fetch).toHaveBeenCalledTimes(1);
  });
});
