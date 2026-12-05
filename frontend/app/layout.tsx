import type { Metadata, Viewport } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import localFont from "next/font/local";
import "./globals.css";

const geistSans = Geist({
  variable: "--font-geist-sans",
  subsets: ["latin"],
});

const geistMono = Geist_Mono({
  variable: "--font-geist-mono",
  subsets: ["latin"],
});

// Display face (Lilita One, closest free match to Supercell's game lettering).
const clashDisplay = localFont({
  src: "./font/LilitaOne-Regular.ttf",
  variable: "--font-clash",
  display: "swap",
});

export const metadata: Metadata = {
  title: "Vizzard: Scout Smarter. Strike with a Plan.",
  description:
    "Vizzard is a Clash of Clans scouting, attack and village planning companion: an Android overlay backed by a team of AI agents.",
  openGraph: {
    title: "Vizzard: Scout Smarter. Strike with a Plan.",
    description:
      "An Android overlay and a team of AI agents that read the base, plan the attack and tell you what to upgrade.",
    type: "website",
  },
};

export const viewport: Viewport = {
  themeColor: "#0a0a0a",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html
      lang="en"
      className={`${geistSans.variable} ${geistMono.variable} ${clashDisplay.variable} h-full antialiased`}
    >
      <body className="min-h-full flex flex-col">{children}</body>
    </html>
  );
}
