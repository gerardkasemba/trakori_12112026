import type { Metadata, Viewport } from "next";
import { currentHomepage } from "@/lib/homepage-flag";
import { SITE_DESCRIPTION, SITE_NAME, SITE_TAGLINE } from "@/lib/seo";
import { siteUrl } from "@/lib/env";
import "./globals.css";

const FIELD_TITLE = "TraKoRi, a free tool, made by a copier tech";
const FIELD_DESCRIPTION =
  "A free tool made by a copier tech. Download the TraKoRi Field Tool, pull an address book and scan-to-email settings, then save or push them.";

export async function generateMetadata(): Promise<Metadata> {
  const field = (await currentHomepage()) === "field";
  const title = field ? FIELD_TITLE : `${SITE_NAME} · ${SITE_TAGLINE}`;
  const description = field ? FIELD_DESCRIPTION : SITE_DESCRIPTION;
  return {
    metadataBase: new URL(siteUrl()),
    title: { default: title, template: `%s · ${SITE_NAME}` },
    description,
    applicationName: SITE_NAME,
    authors: [{ name: "Gerard Kasemba" }],
    creator: "Gerard Kasemba",
    publisher: SITE_NAME,
    category: "business",
    keywords: field
      ? ["TraKoRi", "Field Tool", "copier technician", "scan to email", "copier address book", "Kyocera", "Canon", "Ricoh", "HP", "Xerox"]
      : [
          "TraKoRi",
          "office copier software",
          "print server",
          "scan to email",
          "copier address book",
          "Kyocera",
          "Canon",
          "Ricoh",
          "HP",
          "Xerox",
        ],
    robots: {
      index: true,
      follow: true,
      googleBot: { index: true, follow: true, "max-image-preview": "large", "max-snippet": -1, "max-video-preview": -1 },
    },
    alternates: { canonical: "/" },
    openGraph: {
      type: "website",
      locale: "en_US",
      url: "/",
      siteName: SITE_NAME,
      title,
      description,
    },
    twitter: {
      card: "summary_large_image",
      title,
      description,
    },
    icons: {
      icon: [{ url: "/icon.svg", type: "image/svg+xml" }],
      apple: [{ url: "/apple-icon", sizes: "180x180", type: "image/png" }],
    },
  };
}

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
  themeColor: "#f3efe6",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" suppressHydrationWarning>
      <body className="min-h-dvh bg-paper font-sans text-ink antialiased" suppressHydrationWarning>
        {children}
      </body>
    </html>
  );
}
