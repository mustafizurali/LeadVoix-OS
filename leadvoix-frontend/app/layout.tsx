import type { Metadata } from "next";
import type { CSSProperties } from "react";
import "./globals.css";

import QueryProvider from "@/providers/QueryProvider";
import ThemeProvider from "@/providers/ThemeProvider";

const fontVariables = {
  "--font-geist-sans":
    'Inter, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif',
  "--font-geist-mono":
    'ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Liberation Mono", "Courier New", monospace',
} as CSSProperties;

export const metadata: Metadata = {
  metadataBase: new URL("https://www.leadvoix.com"),

  title: "LeadVoix AI | AI Voice Agents, CRM & Call Intelligence",

  description:
    "LeadVoix helps businesses automatically call, qualify and follow up with leads using AI Voice Agents, CRM automation and Call Intelligence.",

  alternates: {
    canonical: "https://www.leadvoix.com/",
  },

  robots: {
    index: true,
    follow: true,
  },

  openGraph: {
    title: "LeadVoix AI | AI Voice Agents, CRM & Call Intelligence",
    description:
      "Automatically call, qualify and follow up with leads using AI Voice Agents, CRM automation and Call Intelligence.",
    url: "https://www.leadvoix.com/",
    siteName: "LeadVoix AI",
    type: "website",
  },
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html
      lang="en"
      suppressHydrationWarning
      style={fontVariables}
    >
      <body className="font-sans antialiased">
        <QueryProvider>
          <ThemeProvider>
            {children}
          </ThemeProvider>
        </QueryProvider>
      </body>
    </html>
  );
}