import { readFile } from "node:fs/promises";
import { join } from "node:path";
import { ImageResponse } from "next/og";
import { currentHomepage } from "@/lib/homepage-flag";
import { SITE_DESCRIPTION, SITE_NAME, SITE_TAGLINE } from "@/lib/seo";

export const alt = SITE_NAME;
export const size = { width: 1200, height: 630 };
export const contentType = "image/png";

export default async function OpenGraphImage() {
  const homepage = await currentHomepage();
  const field = homepage === "field";
  const coming = homepage === "coming";
  const headline = coming
    ? "Coming soon, for copier techs."
    : field
      ? "A free tool, made by a copier tech."
      : `${SITE_TAGLINE}.`;
  const detail = coming
    ? "Leave your email and we will tell you the moment TraKoRi is ready."
    : field
      ? "Download the TraKoRi Field Tool, pull an address book and scan-to-email settings, then save or push them."
      : SITE_DESCRIPTION;
  const footerLeft = coming ? "Coming soon · notify me" : field ? "Field Tool · free · no account" : "One computer · every copier";
  const display = await readFile(join(process.cwd(), "node_modules/@fontsource/space-grotesk/files/space-grotesk-latin-600-normal.woff"));
  return new ImageResponse(
    (
      <div
        style={{
          width: "100%",
          height: "100%",
          display: "flex",
          background: "#f3efe6",
          color: "#1c2430",
          fontFamily: "Space Grotesk",
        }}
      >
        <div style={{ width: 18, height: "100%", background: "#3d5a2c" }} />
        <div
          style={{
            flex: 1,
            display: "flex",
            flexDirection: "column",
            justifyContent: "space-between",
            padding: "64px 72px",
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: 22 }}>
            <div
              style={{
                width: 84,
                height: 84,
                borderRadius: 42,
                background: "#3d5a2c",
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
              }}
            >
              <svg width="58" height="58" viewBox="0 0 96 96">
                <path
                  d="M14 52 H33 L40 36 L48 66 L55 42 L60 52 H82"
                  fill="none"
                  stroke="#fffdf8"
                  strokeWidth="5.5"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
              </svg>
            </div>
            <div style={{ display: "flex", fontSize: 54, fontWeight: 600, letterSpacing: -1 }}>
              <span>TraKo</span>
              <span style={{ color: "#3d5a2c" }}>R</span>
              <span>i</span>
            </div>
          </div>
          <div style={{ display: "flex", flexDirection: "column", gap: 22, maxWidth: 980 }}>
            <div style={{ display: "flex", fontSize: 64, fontWeight: 600, lineHeight: 1.08, letterSpacing: -1.5 }}>{headline}</div>
            <div style={{ display: "flex", fontSize: 28, lineHeight: 1.35, color: "#545e6c" }}>{detail}</div>
          </div>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", color: "#3d5a2c", fontSize: 24 }}>
            <div style={{ display: "flex" }}>{footerLeft}</div>
            <div style={{ display: "flex" }}>Kyocera · Canon · Ricoh · HP · Xerox</div>
          </div>
        </div>
      </div>
    ),
    {
      ...size,
      fonts: [{ name: "Space Grotesk", data: display, weight: 600, style: "normal" }],
    },
  );
}
