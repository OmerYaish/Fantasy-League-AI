"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

type IconName = "team" | "matches" | "leagues" | "rules";

const LINKS: { href: string; label: string; icon: IconName }[] = [
  { href: "/", label: "הקבוצה שלי", icon: "team" },
  { href: "/matches", label: "משחקים", icon: "matches" },
  { href: "/leagues", label: "ליגות", icon: "leagues" },
  { href: "/rules", label: "חוקים", icon: "rules" },
];

function Icon({ name }: { name: IconName }) {
  const common = { fill: "none", stroke: "currentColor", strokeWidth: 1.8, strokeLinecap: "round" as const, strokeLinejoin: "round" as const };
  return (
    <svg viewBox="0 0 24 24" aria-hidden className="h-5 w-5">
      {name === "team" && <path {...common} d="M8 3 4 5.5 5.5 9H7v12h10V9h1.5L20 5.5 16 3c-.6 1.6-2.2 2.6-4 2.6S8.6 4.6 8 3z" />}
      {name === "matches" && (
        <g {...common}>
          <rect x="3.5" y="5" width="17" height="15" rx="2.5" />
          <path d="M3.5 10h17M8 3v4M16 3v4" />
        </g>
      )}
      {name === "leagues" && <path {...common} d="M7 4h10v4a5 5 0 0 1-10 0zM7 6H4a3 3 0 0 0 3 4m10-4h3a3 3 0 0 1-3 4M10 14.5V18m4-3.5V18M8 21h8l-1-3H9z" />}
      {name === "rules" && (
        <g {...common}>
          <path d="M6 3h9l3 3v15H6z" />
          <path d="M9 10h6M9 14h6M9 18h4" />
        </g>
      )}
    </svg>
  );
}

function isActive(pathname: string, href: string) {
  return href === "/" ? pathname === "/" : pathname.startsWith(href);
}

function Brand() {
  return (
    <Link href="/" className="flex items-center gap-2.5">
      <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-royal-400 to-royal-600 shadow-lg shadow-royal-600/30">
        <svg viewBox="0 0 24 24" aria-hidden className="h-5 w-5 text-white">
          <path fill="currentColor" d="m12 2 2.4 6.9H22l-6 4.4 2.3 7L12 16l-6.3 4.3 2.3-7-6-4.4h7.6z" />
        </svg>
      </span>
      <span className="leading-tight">
        <span className="block text-base font-extrabold tracking-tight">פנטזי ליגת האלופות</span>
        <span className="block text-[11px] font-medium text-royal-400">עונת 2026/27</span>
      </span>
    </Link>
  );
}

export default function AppNav() {
  const pathname = usePathname();
  return (
    <>
      <header className="sticky top-0 z-30 border-b border-white/10 bg-navy-900/80 backdrop-blur-md">
        <div className="mx-auto flex h-16 max-w-7xl items-center justify-between px-4 sm:px-6">
          <Brand />
          <nav aria-label="ניווט ראשי" className="hidden items-center gap-1 rounded-2xl bg-white/5 p-1 lg:flex">
            {LINKS.map((link) => {
              const active = isActive(pathname, link.href);
              return (
                <Link
                  key={link.href}
                  href={link.href}
                  aria-current={active ? "page" : undefined}
                  className={`flex items-center gap-2 rounded-xl px-4 py-2 text-sm font-semibold transition-colors ${
                    active ? "bg-royal-500 text-white shadow-md shadow-royal-600/40" : "text-slate-300 hover:bg-white/10 hover:text-white"
                  }`}
                >
                  <Icon name={link.icon} />
                  {link.label}
                </Link>
              );
            })}
          </nav>
        </div>
      </header>
      {/* Mobile: bottom tab bar */}
      <nav
        aria-label="ניווט ראשי"
        className="fixed inset-x-0 bottom-0 z-30 grid grid-cols-4 border-t border-white/10 bg-navy-900/95 pb-[env(safe-area-inset-bottom)] backdrop-blur-md lg:hidden"
      >
        {LINKS.map((link) => {
          const active = isActive(pathname, link.href);
          return (
            <Link
              key={link.href}
              href={link.href}
              aria-current={active ? "page" : undefined}
              className={`relative flex flex-col items-center gap-1 py-2.5 text-[11px] font-semibold ${active ? "text-white" : "text-slate-400"}`}
            >
              {active && <span aria-hidden className="absolute top-0 h-0.5 w-10 rounded-full bg-royal-400" />}
              <span className={active ? "text-royal-400" : ""}>
                <Icon name={link.icon} />
              </span>
              {link.label}
            </Link>
          );
        })}
      </nav>
    </>
  );
}
