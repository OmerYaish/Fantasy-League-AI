import type { Metadata } from "next";
import { Suspense } from "react";

import LoginPanel from "@/components/auth/LoginPanel";

export const metadata: Metadata = { title: "התחברות | פנטזי ליגת האלופות" };

export default function LoginPage() {
  return (
    <Suspense fallback={<div className="mx-auto mt-10 h-48 max-w-md skeleton" aria-busy="true" />}>
      <LoginPanel />
    </Suspense>
  );
}
