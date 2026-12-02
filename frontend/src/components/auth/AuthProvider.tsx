"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";

import { fetchSession, signOut, type AuthState } from "@/lib/auth";

interface AuthContextValue {
  state: AuthState;
  refresh: () => Promise<void>;
  logout: () => Promise<boolean>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

/** Loads the signed-in user once per page load; pages stay fully usable for guests. */
export default function AuthProvider({ children }: { children: React.ReactNode }) {
  const [state, setState] = useState<AuthState>({ status: "loading" });

  const refresh = useCallback(async () => {
    setState(await fetchSession());
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    fetchSession(fetch, controller.signal).then((next) => {
      if (!controller.signal.aborted) setState(next);
    });
    return () => controller.abort();
  }, []);

  const logout = useCallback(async () => {
    const ok = await signOut();
    if (ok) setState({ status: "guest" });
    return ok;
  }, []);

  const value = useMemo(() => ({ state, refresh, logout }), [state, refresh, logout]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const value = useContext(AuthContext);
  if (value === null) throw new Error("useAuth must be used inside AuthProvider");
  return value;
}
