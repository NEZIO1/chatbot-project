import { Suspense } from "react";
import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import { AppSidebar } from "@/components/chat/app-sidebar";
import { Header } from "@/components/chat/header";
import { UserMenu } from "@/components/chat/user-menu";
import "./globals.css";

const geistSans = Geist({
  variable: "--font-geist-sans",
  subsets: ["latin"],
});

const geistMono = Geist_Mono({
  variable: "--font-geist-mono",
  subsets: ["latin"],
});

export const metadata: Metadata = {
  title: "Chatbot dos Diários Oficiais",
  description: "Pergunte sobre os Diários Oficiais de Contagem e Betim (MG).",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="pt-BR" className={`${geistSans.variable} ${geistMono.variable}`}>
      <body className="flex min-h-screen flex-col bg-background font-sans text-foreground antialiased md:flex-row">
        {/* UserMenu reads the session cookie, which cacheComponents only
            allows behind a Suspense boundary. Two separate instances (mobile
            header, desktop sidebar) — only one is ever visible, but each is
            its own subtree, so each needs its own Suspense boundary. */}
        <Header
          userMenu={
            <Suspense fallback={null}>
              <UserMenu />
            </Suspense>
          }
        />
        <AppSidebar
          userMenu={
            <Suspense fallback={null}>
              <UserMenu />
            </Suspense>
          }
        />
        <main className="flex flex-1 flex-col">{children}</main>
      </body>
    </html>
  );
}
