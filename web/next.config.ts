import path from "path";
import { fileURLToPath } from "url";
import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  poweredByHeader: false,
  // The parent folder also has a lockfile. Without this, the dev server compiles that whole tree and runs out of memory.
  turbopack: {
    root: path.dirname(fileURLToPath(import.meta.url)),
  },
  experimental: {
    serverActions: {
      bodySizeLimit: "1gb",
    },
    // The admin proxy otherwise keeps only the first 10 MB, and a driver file ends as a broken form.
    proxyClientMaxBodySize: "1gb",
  },
  // Phones on the office network, and 127.0.0.1, are not "localhost". Without this,
  // Next.js blocks the dev JavaScript and the menu button does nothing.
  allowedDevOrigins: ["127.0.0.1", "10.*.*.*", "192.168.*.*", "172.*.*.*"],
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          { key: "X-Frame-Options", value: "DENY" },
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
          { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
        ],
      },
    ];
  },
};

export default nextConfig;
