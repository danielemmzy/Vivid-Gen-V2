import "~/styles/globals.css";

import { type Metadata } from "next";
import { Geist, Space_Mono } from "next/font/google";

import { Toaster } from "~/components/ui/sonner";
import { Providers } from "~/components/providers";
import { ThemeProvider } from "~/components/theme-provider";

const geist = Geist({ subsets: ["latin"], variable: "--font-geist-sans" });
const spaceMono = Space_Mono({
  subsets: ["latin"],
  weight: ["400", "700"],
  variable: "--font-space-mono",
});

export const metadata: Metadata = {
  title: "Vivid Gen",
  description: "Vivid Gen is a modern AI-powered content generation platform that helps creators and businesses generate high-quality text, images, and digital assets faster. Built with a scalable full-stack architecture for speed, security, and performance.",
  icons: [{ rel: "icon", url: "/favicon.ico" }],
};

export default function RootLayout({
  children,
}: Readonly<{ children: React.ReactNode }>) {
  return (
    <html
      lang="en"
      className={`${geist.variable} ${spaceMono.variable}`}
      suppressHydrationWarning
    >
      <body className="flex min-h-svh flex-col items-center justify-center">
        <ThemeProvider attribute="class" defaultTheme="dark" enableSystem={false} disableTransitionOnChange>
          <Providers>
            {children}
            <Toaster />
          </Providers>
        </ThemeProvider>
      </body>
    </html>
  );
}