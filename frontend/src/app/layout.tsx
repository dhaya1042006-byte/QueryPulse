import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "QueryPulse — PostgreSQL Query Profiler & Index Workbench",
  description:
    "Profile PostgreSQL EXPLAIN ANALYZE execution trees and verify index speedups.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body className="min-h-screen bg-white text-black antialiased selection:bg-black selection:text-white">
        {children}
      </body>
    </html>
  );
}
