// Google-only sign-in on the client. The browser never sees a token: the backend sets an HttpOnly
// session cookie on this origin, and these helpers only read the public profile and ask to sign out.

export interface AuthUser {
  id: string;
  display_name: string;
  email: string | null;
  avatar_url: string | null;
}

export type AuthState = { status: "loading" } | { status: "guest" } | { status: "authenticated"; user: AuthUser } | { status: "error" };

type Fetch = (input: string, init?: RequestInit) => Promise<Response>;

/** Pages a sign-in may return to; mirrors the backend's allowlist. */
export const RETURN_PATHS = ["/", "/matches", "/leagues", "/rules"] as const;

export function safeNext(path: string | null | undefined): string {
  return path && (RETURN_PATHS as readonly string[]).includes(path) ? path : "/";
}

/** A full-page navigation (not fetch): the backend answers with a redirect to Google. */
export function googleSignInHref(next?: string | null): string {
  return `/api/auth/google/start?next=${encodeURIComponent(safeNext(next))}`;
}

export function loginPageHref(next?: string | null): string {
  const target = safeNext(next);
  return target === "/" ? "/login" : `/login?next=${encodeURIComponent(target)}`;
}

/** Hebrew messages for the short error codes the callback sends to /login. */
export const LOGIN_ERRORS: Record<string, string> = {
  cancelled: "ההתחברות בוטלה. אפשר לנסות שוב בכל עת.",
  expired: "תוקף ניסיון ההתחברות פג. נסו להתחבר שוב.",
  invalid: "לא הצלחנו לאמת את ניסיון ההתחברות. נסו שוב מאותו דפדפן.",
  unverified: "חשבון ה־Google צריך כתובת אימייל מאומתת כדי להתחבר.",
  unavailable: "ההתחברות אינה זמינה כרגע. נסו שוב מאוחר יותר.",
  rate_limited: "היו יותר מדי ניסיונות התחברות בזמן קצר. נסו שוב בעוד מספר דקות.",
  failed: "ההתחברות עם Google נכשלה. נסו שוב.",
};

export function loginErrorMessage(code: string | null | undefined): string | null {
  if (!code) return null;
  return LOGIN_ERRORS[code] ?? LOGIN_ERRORS.failed;
}

function isAuthUser(value: unknown): value is AuthUser {
  if (typeof value !== "object" || value === null) return false;
  const v = value as Record<string, unknown>;
  return typeof v.id === "string" && typeof v.display_name === "string";
}

/**
 * The current session from /api/auth/session (always 200: `{ user }`, null for guests), so guests do not
 * produce a failed request on every page. Error when the server cannot be reached or answers nonsense.
 */
export async function fetchSession(fetchImpl: Fetch = fetch, signal?: AbortSignal): Promise<AuthState> {
  let res: Response;
  try {
    res = await fetchImpl("/api/auth/session", { credentials: "same-origin", cache: "no-store", signal });
  } catch {
    return { status: "error" };
  }
  if (!res.ok) return { status: "error" };
  try {
    const body = (await res.json()) as { user?: unknown };
    if (body.user === null) return { status: "guest" };
    return isAuthUser(body.user) ? { status: "authenticated", user: body.user } : { status: "error" };
  } catch {
    return { status: "error" };
  }
}

/** Revokes the server session; resolves to whether it succeeded. */
export async function signOut(fetchImpl: Fetch = fetch): Promise<boolean> {
  try {
    const res = await fetchImpl("/api/auth/logout", { method: "POST", credentials: "same-origin" });
    return res.ok;
  } catch {
    return false;
  }
}

/** What the navigation shows for each state. */
export function accountView(state: AuthState): { kind: "loading" } | { kind: "sign-in" } | { kind: "account"; name: string; avatar: string | null; initial: string } {
  if (state.status === "loading") return { kind: "loading" };
  if (state.status !== "authenticated") return { kind: "sign-in" };
  const name = state.user.display_name.trim() || "החשבון שלי";
  return { kind: "account", name, avatar: state.user.avatar_url, initial: Array.from(name)[0] ?? "?" };
}
