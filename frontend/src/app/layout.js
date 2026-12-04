import { Inter, Plus_Jakarta_Sans } from "next/font/google";
import "./globals.css";
import AppShell from "@/components/AppShell";
import DesktopUpdater from "@/components/DesktopUpdater";
import GlobalChatPushBridge from "@/components/GlobalChatPushBridge";
import Toaster from "@/components/Toaster";

const fontSans = Inter({
  subsets: ["latin", "latin-ext", "vietnamese"],
  variable: "--font-sans",
  display: "swap",
});

const fontHeading = Plus_Jakarta_Sans({
  subsets: ["latin", "latin-ext"],
  variable: "--font-heading",
  display: "swap",
});

export const metadata = {
  title: "ADA Facebook Automator",
  description: "Enterprise Automation Platform for Facebook Fanpages & Accounts",
  icons: {
    icon: "/icons/app_logo_ada.png",
    shortcut: "/icons/app_logo_ada.png",
    apple: "/icons/app_logo_ada_180.png",
  },
};

export default function RootLayout({ children }) {
  return (
    <html
      lang="vi"
      suppressHydrationWarning
      className={`${fontSans.variable} ${fontHeading.variable} h-full font-sans antialiased`}
      style={{
        "--font-display": "var(--font-heading)",
        "--font-mono": '"SFMono-Regular", Menlo, Consolas, monospace',
      }}
    >
      <body className="flex min-h-full flex-col bg-background text-foreground">
        <AppShell>{children}</AppShell>
        <GlobalChatPushBridge />
        <DesktopUpdater />
        <Toaster />
      </body>
    </html>
  );
}
