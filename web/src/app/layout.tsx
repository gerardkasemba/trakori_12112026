import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: { default: "TraKoRi", template: "%s · TraKoRi" },
  description: "TraKoRi keeps office copiers printing and scanning, and lets the dealer see every copier before it stops.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="min-h-dvh bg-paper font-sans text-ink antialiased">{children}</body>
    </html>
  );
}
