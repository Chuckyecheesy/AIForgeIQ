import type { Metadata } from "next";
import "./globals.css";

import { BuildWatcher } from "@/components/BuildWatcher";
import { SessionProvider } from "@/lib/session";

export const metadata: Metadata = {
  title: "AIForgeIQ",
  description:
    "Evidence-backed Digital Product Passports with an autonomous Change Impact Agent (V0 prototype).",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body className="antialiased">
        <BuildWatcher />
        <SessionProvider>{children}</SessionProvider>
      </body>
    </html>
  );
}
