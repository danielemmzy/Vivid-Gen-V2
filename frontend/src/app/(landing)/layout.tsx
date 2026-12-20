import "~/styles/globals.css";

import type { Metadata } from "next";
import { Geist, Space_Mono } from "next/font/google";
import { ThemeProvider } from "~/components/theme-provider";

const geist = Geist({ subsets: ["latin"], variable: "--font-geist-sans" });

const spaceMono = Space_Mono({
  subsets: ["latin"],
  weight: ["400", "700"],
  variable: "--font-space-mono",
});

export const metadata: Metadata = {
  title: "Vivid Gen — Describe it. Watch it get made.",
  description:
    "Vivid Gen is the AI Director for video: plan scenes, route models automatically, generate media, and finish production in one workspace.",
  icons: [{ rel: "icon", url: "/favicon.ico" }],
};

export default function LandingLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={`${geist.variable} ${spaceMono.variable}`} suppressHydrationWarning>
      <body className="landing-body">
        <ThemeProvider attribute="class" defaultTheme="dark" enableSystem={false} disableTransitionOnChange>
          {children}
        </ThemeProvider>
      </body>
    </html>
  );
}
