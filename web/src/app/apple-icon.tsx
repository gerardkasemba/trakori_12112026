import { ImageResponse } from "next/og";

export const size = { width: 180, height: 180 };
export const contentType = "image/png";

export default function AppleIcon() {
  return new ImageResponse(
    (
      <div
        style={{
          width: "100%",
          height: "100%",
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          background: "#3d5a2c",
        }}
      >
        <div
          style={{
            width: 132,
            height: 132,
            borderRadius: 66,
            background: "#f3efe6",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
          }}
        >
          <svg width="96" height="96" viewBox="0 0 96 96">
            <path
              d="M14 52 H33 L40 36 L48 66 L55 42 L60 52 H82"
              fill="none"
              stroke="#3d5a2c"
              strokeWidth="5.5"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </svg>
        </div>
      </div>
    ),
    size,
  );
}
