import type { Metadata, Viewport } from "next";
import { Assistant } from "next/font/google";

import AuthProvider from "@/components/auth/AuthProvider";
import AppNav from "@/components/layout/AppNav";

import "./globals.css";

const assistant = Assistant({ variable: "--font-assistant", subsets: ["hebrew", "latin"] });

export const metadata: Metadata = {
  title: "Fantasy League AI · פנטזי ליגת האלופות",
  description: "משחק פנטזי עצמאי של ליגת האלופות: בניית סגל, העברות, משחקים, ליגות וחוקים.",
  robots: { index: false, follow: false },
};

export const viewport: Viewport = {
  themeColor: "#0f2a8a",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="he" dir="rtl" className={`${assistant.variable} h-full antialiased`}>
      <body className="flex min-h-full flex-col">
        <AuthProvider>
          <AppNav />
          <main className="mx-auto w-full max-w-7xl flex-1 px-3 pb-28 pt-5 sm:px-6 lg:pb-12 lg:pt-8">{children}</main>
        </AuthProvider>
      </body>
    </html>
  );
}
