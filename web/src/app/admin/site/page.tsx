import type { Metadata } from "next";
import Link from "next/link";
import { addFieldNotice, deleteFieldNotice, saveDownloads, saveHomepage, setFieldNoticeActive } from "./actions";
import { envDownloadHints, homepageOf, loadFieldNotices, savedDownloadUrls } from "@/lib/site-home";
import { createAdminClient } from "@/lib/supabase/admin";

export const metadata: Metadata = { title: "Site" };

export default async function SitePage({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | undefined>>;
}) {
  const query = await searchParams;
  const admin = createAdminClient();
  const [{ data, error }, notices] = await Promise.all([
    admin
      .from("platform_settings")
      .select("homepage, download_office_windows, download_office_unix, download_field_windows, download_field_unix")
      .eq("id", 1)
      .maybeSingle(),
    loadFieldNotices(false),
  ]);
  const schemaMissing = query.schema === "0" || Boolean(error) || !notices.schema;
  const homepage = homepageOf(data?.homepage);
  const saved = savedDownloadUrls(data as Record<string, unknown> | null);
  const hints = envDownloadHints();
  return (
    <>
      <div>
        <h1 className="text-3xl font-semibold">Site</h1>
        <p className="mt-2 text-muted">Choose which homepage localhost:3000 shows, set the download links, and post Field Tool update notices.</p>
      </div>
      {schemaMissing ? (
        <p className="rounded-lg border border-warn/40 bg-warn/10 px-4 py-3 text-sm">
          This site still cannot see the homepage settings. In the Supabase project this site uses, open the SQL editor and run supabase/migrations/20261229000300_site_home.sql. Then refresh this page.
        </p>
      ) : null}
      {query.home === "office" ? <p role="status" className="rounded-lg border border-good/30 bg-good/5 px-4 py-3 text-sm text-good">The office homepage is active. That is the default page.</p> : null}
      {query.home === "field" ? <p role="status" className="rounded-lg border border-good/30 bg-good/5 px-4 py-3 text-sm text-good">The Field Tool homepage is active.</p> : null}
      {query.downloads === "1" ? <p role="status" className="rounded-lg border border-good/30 bg-good/5 px-4 py-3 text-sm text-good">Download links saved.</p> : null}
      {query.bad === "1" ? <p className="rounded-lg border border-bad/30 bg-bad/5 px-4 py-3 text-sm text-bad">Use a full http or https address, or a path that starts with /.</p> : null}
      {query.notice === "1" ? <p role="status" className="rounded-lg border border-good/30 bg-good/5 px-4 py-3 text-sm text-good">The Field Tool notice is posted.</p> : null}
      {query.notice === "on" ? <p role="status" className="rounded-lg border border-good/30 bg-good/5 px-4 py-3 text-sm text-good">That notice is showing on the Field Tool dashboard.</p> : null}
      {query.notice === "off" ? <p role="status" className="rounded-lg border border-line bg-soft px-4 py-3 text-sm">That notice is hidden.</p> : null}
      {query.notice === "deleted" ? <p role="status" className="rounded-lg border border-line bg-soft px-4 py-3 text-sm">That notice was removed.</p> : null}
      {query.notice === "bad" ? <p className="rounded-lg border border-bad/30 bg-bad/5 px-4 py-3 text-sm text-bad">Write a title and the notice text.</p> : null}

      <section className="card space-y-4 p-6">
        <h2 className="text-lg font-semibold">Homepage</h2>
        <p className="text-sm text-muted">The current office homepage is the default. Activate the Field Tool homepage when you want the public site to show only the technician pages and Field Tool downloads. While that homepage is active, office pages, office sign-in, and office downloads stay closed, even if someone types the address. Deactivate it to return to the office homepage.</p>
        <div className="grid gap-4 md:grid-cols-2">
          <div className="rounded-2xl border border-line p-5">
            <div className="flex items-center justify-between gap-3">
              <div className="text-base font-semibold">Office homepage</div>
              <span className={`rounded-full px-2.5 py-1 text-[11px] font-semibold ${homepage === "office" ? "bg-good/10 text-good" : "bg-soft text-muted"}`}>
                {homepage === "office" ? "Active" : "Inactive"}
              </span>
            </div>
            <p className="mt-2 text-sm text-muted">The office site: homepage, downloads, sign-in, pricing, and dealer pages.</p>
            <div className="mt-4 flex flex-wrap gap-2">
              {homepage === "office" ? null : (
                <form action={saveHomepage}>
                  <input type="hidden" name="homepage" value="office" />
                  <button type="submit" className="btn btn-primary">Activate office homepage</button>
                </form>
              )}
              <Link href="/?preview=office" className="btn btn-secondary">Preview</Link>
            </div>
          </div>
          <div className="rounded-2xl border border-line p-5">
            <div className="flex items-center justify-between gap-3">
              <div className="text-base font-semibold">Field Tool homepage</div>
              <span className={`rounded-full px-2.5 py-1 text-[11px] font-semibold ${homepage === "field" ? "bg-good/10 text-good" : "bg-soft text-muted"}`}>
                {homepage === "field" ? "Active" : "Inactive"}
              </span>
            </div>
            <p className="mt-2 text-sm text-muted">The new technician homepage: download the Field Tool, pull an address book, and set scan-to-email.</p>
            <div className="mt-4 flex flex-wrap gap-2">
              {homepage === "field" ? (
                <form action={saveHomepage}>
                  <input type="hidden" name="homepage" value="office" />
                  <button type="submit" className="btn btn-secondary">Deactivate Field homepage</button>
                </form>
              ) : (
                <form action={saveHomepage}>
                  <input type="hidden" name="homepage" value="field" />
                  <button type="submit" className="btn btn-primary">Activate Field homepage</button>
                </form>
              )}
              <Link href="/?preview=field" className="btn btn-secondary">Preview</Link>
            </div>
          </div>
        </div>
      </section>

      <form action={saveDownloads} className="card space-y-4 p-6">
        <h2 className="text-lg font-semibold">Download links</h2>
        <p className="text-sm text-muted">Each download button uses this website. Leave a box empty to keep `/downloads/…`. That address always serves the newest file, so a new version does not need a new download link.</p>
        <label className="block text-sm">Office Windows
          <input name="download_office_windows" defaultValue={saved.officeWindows} placeholder={hints.officeWindows} className="input mt-1" />
        </label>
        <label className="block text-sm">Office Mac &amp; Linux
          <input name="download_office_unix" defaultValue={saved.officeUnix} placeholder={hints.officeUnix} className="input mt-1" />
        </label>
        <label className="block text-sm">Field Tool Windows
          <input name="download_field_windows" defaultValue={saved.fieldWindows} placeholder={hints.fieldWindows} className="input mt-1" />
        </label>
        <label className="block text-sm">Field Tool Mac &amp; Linux
          <input name="download_field_unix" defaultValue={saved.fieldUnix} placeholder={hints.fieldUnix} className="input mt-1" />
        </label>
        <button type="submit" className="btn btn-primary">Save download links</button>
      </form>

      <section className="card space-y-4 p-6">
        <h2 className="text-lg font-semibold">Field Tool update notices</h2>
        <p className="text-sm text-muted">A posted notice appears on the Field Tool dashboard. Hide it when the update is no longer new.</p>
        <form action={addFieldNotice} className="grid max-w-2xl gap-4">
          <label className="text-sm">Title<input name="title" maxLength={120} className="input mt-1" required /></label>
          <label className="text-sm">Notice<textarea name="body" rows={4} maxLength={2000} className="input mt-1" required /></label>
          <button type="submit" className="btn btn-primary w-fit">Post notice</button>
        </form>
        <div className="space-y-3">
          {notices.notices.length === 0 ? <p className="text-sm text-muted">No Field Tool notices yet.</p> : null}
          {notices.notices.map((notice) => (
            <div key={notice.id} className="rounded-2xl border border-line p-4">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <div className="font-semibold">{notice.title}</div>
                  <p className="mt-1 whitespace-pre-wrap text-sm text-muted">{notice.body}</p>
                </div>
                <span className={`rounded-full px-2.5 py-1 text-[11px] font-semibold ${notice.active ? "bg-good/10 text-good" : "bg-soft text-muted"}`}>
                  {notice.active ? "Showing" : "Hidden"}
                </span>
              </div>
              <div className="mt-3 flex flex-wrap gap-2">
                {notice.active ? (
                  <form action={setFieldNoticeActive.bind(null, notice.id, false)}>
                    <button type="submit" className="btn btn-secondary">Hide</button>
                  </form>
                ) : (
                  <form action={setFieldNoticeActive.bind(null, notice.id, true)}>
                    <button type="submit" className="btn btn-secondary">Show</button>
                  </form>
                )}
                <form action={deleteFieldNotice.bind(null, notice.id)}>
                  <button type="submit" className="btn btn-secondary">Delete</button>
                </form>
              </div>
            </div>
          ))}
        </div>
      </section>
    </>
  );
}
