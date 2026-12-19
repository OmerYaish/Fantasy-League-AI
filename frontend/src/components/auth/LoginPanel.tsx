"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useState } from "react";

import Icon from "@/components/ui/Icon";
import { googleSignInHref, loginErrorMessage, safeNext } from "@/lib/auth";

import { useAuth } from "./AuthProvider";

/** Google's "G" mark, as Google's sign-in branding guidelines provide it for sign-in buttons. */
function GoogleMark() {
  return (
    <svg viewBox="0 0 48 48" aria-hidden className="h-5 w-5 shrink-0">
      <path fill="#EA4335" d="M24 9.5c3.54 0 6.71 1.22 9.21 3.6l6.85-6.85C35.9 2.38 30.47 0 24 0 14.62 0 6.51 5.38 2.56 13.22l7.98 6.19C12.43 13.72 17.74 9.5 24 9.5z" />
      <path fill="#4285F4" d="M46.98 24.55c0-1.57-.15-3.09-.38-4.55H24v9.02h12.94c-.58 2.96-2.26 5.48-4.78 7.18l7.73 6c4.51-4.18 7.09-10.36 7.09-17.65z" />
      <path fill="#FBBC05" d="M10.53 28.59c-.48-1.45-.76-2.99-.76-4.59s.27-3.14.76-4.59l-7.98-6.19C.92 16.46 0 20.12 0 24c0 3.88.92 7.54 2.56 10.78l7.97-6.19z" />
      <path fill="#34A853" d="M24 48c6.48 0 11.93-2.13 15.89-5.81l-7.73-6c-2.15 1.45-4.92 2.3-8.16 2.3-6.26 0-11.57-4.22-13.47-9.91l-7.98 6.19C6.51 42.62 14.62 48 24 48z" />
    </svg>
  );
}

export default function LoginPanel() {
  const params = useSearchParams();
  const { state } = useAuth();
  const [redirecting, setRedirecting] = useState(false);
  const next = safeNext(params.get("next"));
  const error = loginErrorMessage(params.get("error"));

  return (
    <section className="mx-auto w-full max-w-md pt-4 sm:pt-10">
      <h1 className="page-title">התחברות</h1>
      <p className="mt-3 text-body leading-relaxed text-ink-200">
        התחברו עם חשבון Google כדי שהחשבון שלכם ב־Fantasy League AI יהיה מוכן לשמירת הקבוצה והליגות. בכניסה הראשונה
        החשבון נוצר אוטומטית.
      </p>

      {error && (
        <p role="alert" className="notice notice-error mt-6">
          <Icon name="alert" className="mt-0.5 h-5 w-5 text-foul" />
          {error}
        </p>
      )}

      {state.status === "authenticated" ? (
        <div className="mt-8 rounded-md border border-ink-700 p-5">
          <p className="text-body">
            אתם מחוברים בתור <strong className="font-bold text-snow">{state.user.display_name}</strong>.
          </p>
          <Link href={next} className="btn btn-primary mt-4 w-full">
            המשך לאפליקציה
          </Link>
        </div>
      ) : (
        <div className="mt-8">
          <a
            href={googleSignInHref(next)}
            onClick={() => setRedirecting(true)}
            aria-disabled={redirecting}
            className={`btn min-h-12 w-full gap-3 rounded-md bg-white text-base font-bold text-[#1f1f1f] transition-colors hover:bg-[#f1f3f4] ${
              redirecting ? "pointer-events-none opacity-70" : ""
            }`}
          >
            <GoogleMark />
            {redirecting ? "מעביר ל־Google…" : "המשך עם Google"}
          </a>
          <p className="mt-3 text-xs leading-relaxed text-ink-400">
            אנחנו מקבלים מ־Google רק את השם, כתובת האימייל ותמונת הפרופיל. אין גישה לג׳ימייל, לדרייב או ליומן, ואין
            סיסמה נפרדת לאפליקציה.{" "}
            <Link href="/privacy" className="font-semibold text-spark-hi underline-offset-4 hover:underline">
              מידע על פרטיות
            </Link>
          </p>
        </div>
      )}

      <p className="mt-10 border-t border-ink-700 pt-5 text-sm text-ink-300">
        אפשר להמשיך גם בלי להתחבר:{" "}
        <Link href="/matches" className="font-semibold text-spark-hi underline-offset-4 hover:underline">
          משחקים
        </Link>
        {" · "}
        <Link href="/rules" className="font-semibold text-spark-hi underline-offset-4 hover:underline">
          חוקים
        </Link>
        {" · "}
        <Link href="/" className="font-semibold text-spark-hi underline-offset-4 hover:underline">
          הקבוצה שלי
        </Link>
      </p>
    </section>
  );
}
