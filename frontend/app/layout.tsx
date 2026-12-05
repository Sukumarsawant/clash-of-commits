import type { Metadata, Viewport } from "next";
import { Geist } from "next/font/google";
import localFont from "next/font/local";
import "./globals.css";

const geistSans = Geist({
  variable: "--font-geist-sans",
  subsets: ["latin"],
});

// Display face for the wordmark and numerals. This is Lilita One, the closest free match to Supercell's game
// lettering. Supercell's own font is proprietary and is not in this repo: with a licensed copy, put the file in
// app/font/ and point `src` below at it; nothing else needs to change.
const display = localFont({
  src: "./font/LilitaOne-Regular.ttf",
  variable: "--font-display",
  display: "swap",
});

export const metadata: Metadata = {
  title: "Vizzard: Scout Smarter. Strike with a Plan.",
  description:
    "Vizzard is a Clash of Clans scouting, attack and village planning companion: an Android overlay backed by a team of AI agents.",
  openGraph: {
    title: "Vizzard: Scout Smarter. Strike with a Plan.",
    description: "An Android overlay and a team of AI agents that read the base, plan the attack and tell you what to upgrade.",
    type: "website",
  },
};

export const viewport: Viewport = {
  themeColor: "#0a0a0a",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className={`${geistSans.variable} ${display.variable} h-full antialiased`}>
      <body className="min-h-full flex flex-col">{children}</body>
    </html>
  );
}
