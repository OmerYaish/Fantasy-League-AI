import type { Metadata } from "next";
import { Rubik } from "next/font/google";

import AppNav from "@/components/layout/AppNav";

import "./globals.css";

const rubik = Rubik({
  variable: "--font-rubik",
  subsets: ["hebrew", "latin"],
});

export const metadata: Metadata = {
  title: "פנטזי ליגת האלופות",
  description: "משחק פנטזי של ליגת האלופות עם תחזיות לשחקנים ואופטימיזציה של הרכב.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="he" dir="rtl" className={`${rubik.variable} h-full antialiased`}>
      <body className="flex min-h-full flex-col">
        <AppNav />
        <main className="mx-auto w-full max-w-7xl flex-1 px-4 pb-24 pt-4 sm:px-6 lg:pb-10">{children}</main>
      </body>
    </html>
  );
}
