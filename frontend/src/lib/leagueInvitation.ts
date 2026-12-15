import { normalizeInviteCode, validateInviteCode } from "./leagues";

export const INVITATION_KEY = "fl_league_invitation_v1";
type Storage = Pick<globalThis.Storage, "getItem" | "setItem" | "removeItem">;

export function invitationFromHash(hash: string): string | null {
  const raw = new URLSearchParams(hash.replace(/^#/, "")).get("join");
  if (raw === null) return null;
  const error = validateInviteCode(raw);
  if (error) throw new Error(error);
  return normalizeInviteCode(raw);
}

export function saveInvitation(storage: Storage, raw: string): string {
  const error = validateInviteCode(raw);
  if (error) throw new Error(error);
  const code = normalizeInviteCode(raw);
  storage.setItem(INVITATION_KEY, code);
  return code;
}

export function readInvitation(storage: Storage): string | null {
  const raw = storage.getItem(INVITATION_KEY);
  if (raw === null) return null;
  if (validateInviteCode(raw)) throw new Error("ההזמנה השמורה אינה תקינה. הזינו את הקוד מחדש.");
  return normalizeInviteCode(raw);
}

export function invitationLink(origin: string, code: string): string {
  if (validateInviteCode(code)) throw new Error("קוד ההזמנה אינו תקין.");
  const url = new URL("/leagues", origin);
  url.hash = `join=${normalizeInviteCode(code)}`;
  return url.href;
}
