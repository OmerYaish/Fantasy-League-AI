"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

import AccountMenu from "@/components/auth/AccountMenu";
import CompetitionMark from "@/components/ui/CompetitionMark";
import Icon, { type IconName } from "@/components/ui/Icon";

const LINKS: { href: string; label: string; icon: IconName }[] = [
  { href: "/", label: "הקבוצה שלי", icon: "team" },
  { href: "/matches", label: "משחקים", icon: "matches" },
  { href: "/leagues", label: "ליגות", icon: "leagues" },
  { href: "/rules", label: "חוקים", icon: "rules" },
];

function isActive(pathname: string, href: string) {
  return href === "/" ? pathname === "/" : pathname.startsWith(href);
}

/** Wordmark: the name, with "AI" in electric blue. */
function Brand() {
  return (
    <Link href="/" className="flex items-end gap-2" aria-label="Fantasy League AI, לדף הקבוצה">
      <span className="text-xl font-extrabold tracking-tight text-white">פנטזי ליג</span>
      <span className="num mb-[3px] text-base font-extrabold text-spark-hi">AI</span>
      <span className="mb-1 ms-2 hidden items-center gap-1.5 border-s border-white/15 ps-3 text-xs font-semibold text-snow/70 sm:inline-flex">
        <CompetitionMark className="h-4 w-4 text-spark-hi" />
        ליגת האלופות · <span className="num">2026/27</span>
      </span>
    </Link>
  );
}

export default function AppNav() {
  const pathname = usePathname();
  return (
    <>
      <header className="shell sticky top-0 z-30 border-b border-spark/15">
        <div className="relative mx-auto flex h-14 max-w-7xl items-center justify-between px-3 sm:px-6 lg:h-16">
          <Brand />
          <div className="flex h-full items-center gap-2 lg:gap-4">
          <nav aria-label="ניווט ראשי" className="hidden h-full items-stretch gap-1 lg:flex">
            {LINKS.map((link) => {
              const active = isActive(pathname, link.href);
              return (
                <Link
                  key={link.href}
                  href={link.href}
                  aria-current={active ? "page" : undefined}
                  className={`relative flex items-center gap-2 px-4 text-body font-bold transition-colors ${
                    active ? "text-snow" : "text-snow/65 hover:text-snow"
                  }`}
                >
                  <Icon name={link.icon} />
                  {link.label}
                  {active && <span aria-hidden className="absolute inset-x-3 bottom-0 h-[3px] rounded-full bg-spark" />}
                </Link>
              );
            })}
          </nav>
          <AccountMenu />
          </div>
        </div>
      </header>
      {/* Mobile: bottom tab bar within thumb reach */}
      <nav
        aria-label="ניווט ראשי"
        className="fixed inset-x-0 bottom-0 z-30 grid grid-cols-4 border-t border-ink-700 bg-ink-950 pb-[env(safe-area-inset-bottom)] lg:hidden"
      >
        {LINKS.map((link) => {
          const active = isActive(pathname, link.href);
          return (
            <Link
              key={link.href}
              href={link.href}
              aria-current={active ? "page" : undefined}
              className={`relative flex min-h-14 flex-col items-center justify-center gap-0.5 text-xs font-bold ${active ? "text-white" : "text-ink-300"}`}
            >
              {active && <span aria-hidden className="absolute inset-x-5 top-0 h-[3px] rounded-full bg-spark" />}
              <Icon name={link.icon} className="h-[1.375rem] w-[1.375rem]" />
              {link.label}
            </Link>
          );
        })}
      </nav>
    </>
  );
}
