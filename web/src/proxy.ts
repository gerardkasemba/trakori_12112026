import { NextResponse, type NextRequest } from "next/server";
import { currentHomepage } from "@/lib/homepage-flag";
import { isOfficeDownloadPath, isOfficePublicPath, officeClosedDownloadMessage, officeSiteOpen } from "@/lib/office-gate";
import { updateSession } from "@/lib/supabase/proxy";

const PRIVATE = ["/dashboard", "/admin", "/account"];

export async function proxy(request: NextRequest) {
  const { response, signedIn } = await updateSession(request);
  const path = request.nextUrl.pathname;
  if (isOfficePublicPath(path) && !officeSiteOpen(await currentHomepage())) {
    if (isOfficeDownloadPath(path) || path.startsWith("/api/")) {
      return new NextResponse(isOfficeDownloadPath(path) ? officeClosedDownloadMessage(path) : "Not found", {
        status: 404,
        headers: { "Content-Type": "text/plain; charset=utf-8", "Cache-Control": "no-store" },
      });
    }
    const home = request.nextUrl.clone();
    home.pathname = "/";
    home.search = "";
    return NextResponse.redirect(home);
  }
  if (!signedIn && PRIVATE.some((root) => path === root || path.startsWith(`${root}/`))) {
    const login = request.nextUrl.clone();
    login.pathname = path === "/account" || path.startsWith("/account/") ? "/office/login" : "/login";
    login.search = `?next=${encodeURIComponent(path)}`;
    return NextResponse.redirect(login);
  }
  return response;
}

export const config = {
  // Pages only. The host API authenticates with its own token and never uses cookies.
  matcher: ["/((?!api/host|_next/static|_next/image|icon.svg|apple-icon|opengraph-image|twitter-image|manifest.webmanifest|robots.txt|sitemap.xml|.*\\.(?:svg|png|jpg|jpeg|gif|webp|ico)$).*)"],
};
