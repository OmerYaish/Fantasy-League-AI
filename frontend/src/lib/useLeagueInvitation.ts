"use client";

import { useEffect, useSyncExternalStore } from "react";

import { INVITATION_KEY, invitationFromHash, readInvitation, saveInvitation } from "./leagueInvitation";

const EVENT = "league-invitation-change";
const FAILED = "!invitation-unavailable";
let captureFailed = false;
const publish = () => window.dispatchEvent(new Event(EVENT));
function snapshot() {
  try {
    return captureFailed ? FAILED : readInvitation(window.sessionStorage);
  } catch {
    return FAILED;
  }
}
function subscribe(notify: () => void) {
  window.addEventListener(EVENT, notify);
  window.addEventListener("storage", notify);
  return () => {
    window.removeEventListener(EVENT, notify);
    window.removeEventListener("storage", notify);
  };
}

export function useLeagueInvitation() {
  const value = useSyncExternalStore(subscribe, snapshot, () => null);
  useEffect(() => {
    const capture = () => {
      try {
        const code = invitationFromHash(window.location.hash);
        if (code === null) return;
        saveInvitation(window.sessionStorage, code);
        captureFailed = false;
        window.history.replaceState(null, "", window.location.pathname + window.location.search);
      } catch {
        captureFailed = true;
      }
      publish();
    };
    capture();
    window.addEventListener("hashchange", capture);
    return () => window.removeEventListener("hashchange", capture);
  }, []);
  return {
    code: value === FAILED ? null : value,
    error: value === FAILED ? "לא ניתן לשמור את ההזמנה בדפדפן. שמרו את הקישור והזינו את הקוד מחדש לפני המשך ההתחברות." : null,
    remember(raw: string) {
      const code = saveInvitation(window.sessionStorage, raw);
      captureFailed = false;
      publish();
      return code;
    },
    clear(expectedCode?: string) {
      if (expectedCode && readInvitation(window.sessionStorage) !== expectedCode) return;
      window.sessionStorage.removeItem(INVITATION_KEY);
      captureFailed = false;
      publish();
    },
  };
}
