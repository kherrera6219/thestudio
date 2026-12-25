import type { Metadata } from "next";
import type { ReactNode } from "react";
import { headers } from "next/headers";
import { Inter, JetBrains_Mono } from "next/font/google";

import { THEME_SCRIPT } from "./lib/theme";
import "./globals.css";

const displayFont = Inter({
  subsets: ["latin"],
  variable: "--font-display",
  preload: false,
  display: "optional",
});
const monoFont = JetBrains_Mono({
  subsets: ["latin"],
  variable: "--font-mono",
  weight: ["400", "500", "700"],
  preload: false,
  display: "optional",
});

export const metadata: Metadata = {
  title: "theStudio — Studio Console",
  description: "AI film studio: talk an idea through with the Producer, follow the shoot and screen the cut.",
};

type RootLayoutProps = {
  children: ReactNode;
};

import { DialogProvider } from "./components/dialog-provider";

export default async function RootLayout({ children }: RootLayoutProps) {
  // Reading the header also makes every page render per request, which the nonce needs.
  const nonce = (await headers()).get("x-nonce") ?? undefined;

  return (
    <html lang="en" className={`${displayFont.variable} ${monoFont.variable}`} suppressHydrationWarning>
      <head>
        {/* The browser hides the nonce from scripts, so React sees an empty one. */}
        <script nonce={nonce} suppressHydrationWarning dangerouslySetInnerHTML={{ __html: THEME_SCRIPT }} />
      </head>
      <body>
        <a className="skip-link" href="#main-content">
          Skip to main content
        </a>
        <DialogProvider>
          {children}
        </DialogProvider>
      </body>
    </html>
  );
}
