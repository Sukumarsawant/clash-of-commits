import type { Metadata } from "next";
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

const blockhead = localFont({
  src: "./font/Blockhead.otf",
  variable: "--font-blockhead",
  display: "swap",
});

export const metadata: Metadata = {
  title: "Vizzard — Scout Smarter. Strike with a Plan.",
  description:
    "Turn a quick Clash of Clans scout into a clearer attack plan with Vizzard tactical insights and decision support.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html
      lang="en"
      className={`${geistSans.variable} ${geistMono.variable} ${blockhead.variable} h-full antialiased`}
    >
      <body className="min-h-full flex flex-col">{children}</body>
    </html>
  );
}
