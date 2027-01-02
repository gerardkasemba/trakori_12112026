// Run with: npm test
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

process.env.ACCESS_CODE_PEPPER = "test-pepper-that-is-at-least-32-characters-long";

const codes = await import("../src/lib/codes");
const { checkInSchema, clientSchema, dealerJoinSchema, pairSchema } = await import("../src/lib/validation");
const { safeNext } = await import("../src/lib/redirects");
const { connectionOf, lowSupplies } = await import("../src/lib/format");
const { clientAddress, resetLimits, tooMany } = await import("../src/lib/rate-limit");
const { knownBrand, sameBrand } = await import("../src/lib/driver-brands");
const { PUBLIC_PATHS, absoluteUrl, pageMetadata } = await import("../src/lib/seo");
const { cleanDownloadUrl, homepageOf } = await import("../src/lib/site-home");
const { fieldSiteOpen, isFieldDownloadPath, isFieldPublicPath, isOfficeDownloadPath, isOfficePublicPath, officeSiteOpen, publicPathsFor } = await import("../src/lib/office-gate");
const { cleanComingSoonEmail } = await import("../src/lib/coming-soon");
const { COMING_SOON_LAUNCH_AT, comingSoonRemaining } = await import("../src/lib/coming-soon-launch");
const { customerDownloadUrl, latestReleaseUrl, websiteDownload } = await import("../src/lib/downloads");
const { appKind, cleanInstallId, downloadPlatform, runPlatform } = await import("../src/lib/app-usage");
const { cleanFeedbackEmail, cleanFeedbackMessage, cleanFeedbackName, cleanFeedbackPlatform } = await import("../src/lib/field-feedback");

test("access codes look like TK-XXXX-XXXX-XXXX and are unique", () => {
  const seen = new Set<string>();
  for (let i = 0; i < 2000; i++) {
    const code = codes.newAccessCode();
    assert.match(code, /^TK-[0-9A-HJKMNP-TV-Z]{4}-[0-9A-HJKMNP-TV-Z]{4}-[0-9A-HJKMNP-TV-Z]{4}$/);
    seen.add(code);
  }
  assert.equal(seen.size, 2000);
});

test("a code typed loosely still matches", () => {
  const code = codes.newAccessCode();
  const hash = codes.hashAccessCode(code);
  assert.equal(codes.hashAccessCode(code.toLowerCase()), hash);
  assert.equal(codes.hashAccessCode(code.replace(/-/g, " ")), hash);
  assert.equal(codes.hashAccessCode(code.slice(3)), hash, "without the TK- prefix");
  assert.equal(codes.normalizeAccessCode("TK-0O1I-LLLL-2222"), "001111112222");
  assert.equal(codes.normalizeAccessCode("TK-SHORT"), "");
  assert.equal(codes.normalizeAccessCode("TK-UUUU-UUUU-UUUU"), "", "U is not in the alphabet");
});

test("hashes depend on the pepper and differ between codes and tokens", () => {
  const code = codes.newAccessCode();
  const first = codes.hashAccessCode(code);
  assert.notEqual(first, codes.hashHostToken(code));
  process.env.ACCESS_CODE_PEPPER = "a-different-pepper-that-is-long-enough-123";
  assert.notEqual(codes.hashAccessCode(code), first);
  process.env.ACCESS_CODE_PEPPER = "test-pepper-that-is-at-least-32-characters-long";
});

test("host tokens are long and only well-formed bearer headers are accepted", () => {
  const token = codes.newHostToken();
  assert.ok(token.startsWith("tkh_") && token.length >= 47);
  assert.equal(codes.bearerToken(`Bearer ${token}`), token);
  assert.equal(codes.bearerToken(token), "");
  assert.equal(codes.bearerToken("Bearer tkh_short"), "");
  assert.equal(codes.bearerToken(`Bearer ${token}; drop table`), "");
});

test("the Python host's real check-in passes the API's validation", () => {
  const sample = JSON.parse(readFileSync(new URL("./sample-check-in.json", import.meta.url), "utf8"));
  const parsed = checkInSchema.safeParse(sample);
  assert.ok(parsed.success, JSON.stringify(parsed.success ? null : parsed.error.issues.slice(0, 3)));
  assert.equal(parsed.data.copiers.length, 2);
  assert.equal(parsed.data.copiers[0]?.supplies.cyan_toner, null);
});

test("a check-in that is too big or malformed is refused", () => {
  const copier = { local_id: "x", monitor: { alerts: Array.from({ length: 41 }, () => ({ severity: "w", text: "t" })) } };
  assert.equal(checkInSchema.safeParse({ copiers: [copier] }).success, false);
  assert.equal(checkInSchema.safeParse({ copiers: [{ local_id: "" }] }).success, false);
  assert.equal(checkInSchema.safeParse({ copiers: Array.from({ length: 201 }, (_, i) => ({ local_id: `c${i}` })) }).success, false);
  assert.equal(checkInSchema.safeParse({ copiers: [{ local_id: "x", monitor: { read_at: 1 } }] }).success, false);
  assert.equal(checkInSchema.safeParse({ copiers: [{ local_id: "x", monitor: { read_at: 9_999_999_999 } }] }).success, false);
  assert.equal(checkInSchema.safeParse({ host: { complete: true }, copiers: [] }).success, true);
  assert.equal(pairSchema.safeParse({ code: "x".repeat(41) }).success, false);
});

test("dealer sign-up checks passwords, terms and the bot trap", () => {
  const base = {
    company_name: "Acme Copiers",
    contact_name: "Alice",
    email: "alice@acme.test",
    password: "long-enough-1",
    password_again: "long-enough-1",
    agree: "on",
    brands: ["Ricoh", "HP"],
    copiers_under_contract: "300",
  };
  const ok = dealerJoinSchema.safeParse(base);
  assert.ok(ok.success);
  assert.equal(ok.data.copiers_under_contract, 300);
  assert.equal(dealerJoinSchema.safeParse({ ...base, password_again: "different-1" }).success, false);
  assert.equal(dealerJoinSchema.safeParse({ ...base, agree: undefined }).success, false);
  assert.equal(dealerJoinSchema.safeParse({ ...base, company_fax: "spam" }).success, false);
  assert.equal(dealerJoinSchema.safeParse({ ...base, brands: ["NotABrand"] }).success, false);
});

test("client form needs a name and a sensible copier count", () => {
  assert.ok(clientSchema.safeParse({ business_name: "Smith Dental", copier_limit: "2" }).success);
  assert.equal(clientSchema.safeParse({ business_name: "S", copier_limit: "2" }).success, false);
  assert.equal(clientSchema.safeParse({ business_name: "Smith Dental", copier_limit: "0" }).success, false);
  assert.equal(clientSchema.safeParse({ business_name: "Smith Dental", copier_limit: "2", email: "nope" }).success, false);
});

test("sign-in only returns to pages on this site", () => {
  assert.equal(safeNext("/dashboard/clients/1"), "/dashboard/clients/1");
  assert.equal(safeNext("https://evil.test"), "/dashboard");
  assert.equal(safeNext("//evil.test"), "/dashboard");
  assert.equal(safeNext("/\\evil.test"), "/dashboard");
});

test("auth tries are limited and the platform address is preferred", () => {
  resetLimits();
  const now = 1_700_000_000_000;
  for (let i = 0; i < 8; i++) assert.equal(tooMany("signin:1", 8, 15 * 60_000, now + i), false);
  assert.equal(tooMany("signin:1", 8, 15 * 60_000, now + 8), true);
  assert.equal(tooMany("signin:1", 8, 15 * 60_000, now + 16 * 60_000), false);
  const headers = {
    get(name: string) {
      if (name === "x-real-ip") return "203.0.113.9";
      if (name === "x-forwarded-for") return "1.1.1.1, 198.51.100.4";
      return null;
    },
  };
  assert.equal(clientAddress(headers), "203.0.113.9");
  assert.equal(clientAddress({ get: (name) => (name === "x-forwarded-for" ? "1.1.1.1, 198.51.100.4" : null) }), "198.51.100.4");
});

test("connection state and low supplies", () => {
  const now = Date.parse("2026-12-11T12:00:00Z");
  assert.equal(connectionOf(null, now), "waiting");
  assert.equal(connectionOf({ last_seen_at: "2026-12-11T11:50:00Z", revoked_at: null }, now), "connected");
  assert.equal(connectionOf({ last_seen_at: "2026-12-11T10:00:00Z", revoked_at: null }, now), "offline");
  assert.equal(connectionOf({ last_seen_at: "2026-12-11T11:59:00Z", revoked_at: "2026-12-11T11:59:30Z" }, now), "disconnected");
  assert.deepEqual(lowSupplies({ black_toner: 9, cyan_toner: null, unit_drum: 62 }), ["Black toner"]);
});

test("alerts combine down, jam, service codes and low toner", async () => {
  const { alertsForCopier, offlineAlert } = await import("../src/lib/attention");
  const rows = alertsForCopier({
    id: "c1",
    name: "Front",
    status: "Offline",
    supplies: { black_toner: 8, cyan_toner: 40 },
    alerts: [{ text: "Paper jam" }, { text: "SC542" }],
    codes: [],
  });
  assert.deepEqual(rows.map((row) => row.kind), ["down", "jam", "service_code", "toner"]);
  assert.equal(rows[0]?.urgency, 1);
  assert.equal(rows[3]?.fingerprint, "copier:c1:toner:black_toner");
  assert.equal(offlineAlert("h1", "Front desk", null).kind, "offline");
});

test("page counts stay unlabeled until the copier names black or color", async () => {
  const { splitMeters, pagesUsed, snapshotFrom, billingDate } = await import("../src/lib/meters");
  assert.deepEqual(splitMeters([{ label: "Total", pages: 1000 }, { label: "Counter 2", pages: 40 }]), {
    black: null,
    color: null,
    total: 1000,
  });
  assert.deepEqual(splitMeters([{ label: "Total", pages: 1000 }, { label: "Black", pages: 800 }]), {
    black: 800,
    color: 200,
    total: 1000,
  });
  assert.equal(pagesUsed(100, 140), 40);
  assert.equal(pagesUsed(140, 100), null);
  assert.equal(billingDate(2026, 12, 1), "2026-12-01");
  const shot = snapshotFrom(
    { black: null, color: null, total: 500, last_seen_at: "2026-11-02T00:00:00Z" },
    [{ read_at: "2026-12-01T08:00:00Z", total_pages: 480, meters: [{ label: "Total", pages: 480 }] }],
    "2026-12-01",
    "2026-12-11",
  );
  assert.equal(shot?.estimated, false);
  assert.equal(shot?.counts.total, 480);
  const missed = snapshotFrom(
    { black: null, color: null, total: 500, last_seen_at: "2026-11-02T00:00:00Z" },
    [{ read_at: "2026-11-20T15:00:00Z", total_pages: 470, meters: [{ label: "Total", pages: 470 }] }],
    "2026-12-01",
    "2026-12-11",
  );
  assert.equal(missed?.estimated, true);
  assert.equal(missed?.counts.total, 470);
});

test("toner under the shipping window is listed once, and a jump means it was installed", async () => {
  const { tonerNeeds, shipmentStillCovers, daysFromText } = await import("../src/lib/ship-list");
  assert.equal(daysFromText("About 6–11 working days"), 6);
  const needs = tonerNeeds(
    { black_toner: 12 },
    [{ text: "Black toner is at 12%. About 6–11 working days.", act: true, supply: "black_toner", days: 6 }],
    [{ label: "black toner", days: "about 6 days" }],
    14,
  );
  assert.equal(needs.length, 1);
  assert.equal(needs[0]?.supplyKey, "black_toner");
  assert.equal(tonerNeeds({ black_toner: 80 }, [{ text: "Black toner is at 80%. About 40–60 working days.", days: 40, supply: "black_toner" }], [], 14).length, 0);
  assert.equal(shipmentStillCovers(8, 12), true);
  assert.equal(shipmentStillCovers(8, 70), false);
});

test("each client is billed from its own terms", async () => {
  const {
    chargeFor,
    formatRate,
    invoiceText,
    money,
    pageTotals,
    parseTerms,
    termsFromForm,
    billStanding,
  } = await import("../src/lib/billing-terms");
  assert.equal(parseTerms({}).plan, "none");
  assert.equal(formatRate(80), "$0.008");
  assert.equal(formatRate(125), "$0.0125");
  assert.equal(money(1250), "$12.50");

  const perPage = parseTerms({ plan: "per_page", blackRate: 125, colorRate: 800, minimumCents: 0, payMethod: "check" });
  const usage = pageTotals([
    { blackUsed: 1000, colorUsed: 80, waiting: false, estimated: false },
    { blackUsed: 0, colorUsed: 20, waiting: false, estimated: false },
  ]);
  const priced = chargeFor(perPage, usage);
  assert.equal(priced.ready, true);
  assert.equal(priced.cents, 1250 + 800);

  const overage = chargeFor(
    parseTerms({ plan: "base_overage", baseCents: 5000, includedBlack: 1000, includedColor: 0, blackRate: 100, colorRate: 0 }),
    pageTotals([{ blackUsed: 1500, colorUsed: 0, waiting: false, estimated: false }]),
  );
  assert.equal(overage.cents, 5500);
  const withMinimum = chargeFor(
    parseTerms({ plan: "base_overage", baseCents: 5000, includedBlack: 1000, blackRate: 100, minimumCents: 6000 }),
    pageTotals([{ blackUsed: 1500, colorUsed: 0, waiting: false, estimated: false }]),
  );
  assert.equal(withMinimum.cents, 6000);

  const missing = chargeFor(perPage, pageTotals([{ blackUsed: null, colorUsed: null, waiting: false, estimated: false }]));
  assert.equal(missing.ready, false);
  assert.equal(missing.cents, null);
  const waiting = chargeFor(perPage, pageTotals([{ blackUsed: 10, colorUsed: 1, waiting: true, estimated: false }]));
  assert.equal(waiting.ready, false);
  const flat = chargeFor(parseTerms({ plan: "flat", flatCents: 2500 }), pageTotals([{ blackUsed: null, colorUsed: null, waiting: true, estimated: false }]));
  assert.equal(flat.cents, 2500);
  assert.equal(chargeFor(parseTerms({}), pageTotals([])).cents, null);

  const paid = billStanding(perPage, priced, {
    id: "b1",
    client_id: "c1",
    amount_cents: 900,
    summary: "saved",
    status: "paid",
    sent_at: null,
    sent_to: "billing@example.com",
    sent_via: "email",
    paid_on: "2026-12-05",
    paid_method: "check",
    paid_reference: "1042",
    recorded_email: "owner@example.com",
    receipt_at: null,
  });
  assert.equal(paid.cents, 900);
  assert.equal(paid.label, "Paid $9.00");

  const form = new FormData();
  form.set("plan", "flat");
  form.set("flat", "36.50");
  form.set("pay_method", "check");
  form.set("bill_to_email", "not-an-email");
  assert.deepEqual(termsFromForm(form), { error: "email" });
  form.set("bill_to_email", "billing@example.com");
  form.set("bill_to_name", "Accounts");
  const saved = termsFromForm(form);
  assert.ok(!("error" in saved));
  if (!("error" in saved)) assert.equal(saved.terms.flatCents, 3650);

  const letter = invoiceText({
    company: "North Office",
    client: "City Hall",
    period: "December 2026",
    lines: ["Flat monthly $36.50"],
    cents: 3650,
    payLabel: "Check",
    billToName: "Accounts",
    instructions: "Mail checks to 1 Main Street.",
    meters: [],
  });
  assert.match(letter, /Amount due: \$36\.50/);
  assert.match(letter, /How to pay: Check/);
  assert.match(letter, /1 Main Street/);

  const withServices = parseTerms({
    plan: "flat",
    flatCents: 1000,
    services: [
      { id: "toner", name: "Automatic toner delivery", cents: 2500, cadence: "monthly" },
      { id: "setup", name: "Copier setup and sharing", cents: 15000, cadence: "once", periodYear: 2026, periodMonth: 12 },
    ],
  });
  const december = chargeFor(withServices, pageTotals([]), { year: 2026, month: 12 });
  assert.equal(december.cents, 1000 + 2500 + 15000);
  assert.match(december.lines.join("\n"), /Copier setup and sharing \(this period\)/);
  const november = chargeFor(withServices, pageTotals([]), { year: 2026, month: 11 });
  assert.equal(november.cents, 1000 + 2500);
  const serviceOnly = chargeFor(
    parseTerms({ services: [{ name: "Service call", cents: 7500, cadence: "once", periodYear: 2026, periodMonth: 3 }] }),
    pageTotals([]),
    { year: 2026, month: 3 },
  );
  assert.equal(serviceOnly.ready, true);
  assert.equal(serviceOnly.cents, 7500);
  const blocked = chargeFor(
    parseTerms({ plan: "per_page", blackRate: 100, services: [{ name: "Service call", cents: 7500, cadence: "monthly" }] }),
    pageTotals([{ blackUsed: null, colorUsed: null, waiting: false, estimated: false }]),
    { year: 2026, month: 3 },
  );
  assert.equal(blocked.ready, false);
  assert.equal(blocked.cents, null);
  assert.match(blocked.lines.join("\n"), /Service call/);

  const serviceForm = new FormData();
  serviceForm.set("plan", "none");
  serviceForm.set("pay_method", "check");
  serviceForm.set("year", "2026");
  serviceForm.set("month", "12");
  serviceForm.append("service_name", "Move or add a copier");
  serviceForm.append("service_amount", "85.00");
  serviceForm.append("service_cadence", "once");
  serviceForm.append("service_catalog", "move");
  serviceForm.append("service_id", "move-1");
  const serviceTerms = termsFromForm(serviceForm);
  assert.ok(!("error" in serviceTerms));
  if (!("error" in serviceTerms)) {
    assert.equal(serviceTerms.terms.services[0]?.cents, 8500);
    assert.equal(serviceTerms.terms.services[0]?.periodMonth, 12);
  }
});

test("usage, opportunities and copier filters stay tied to the readings", async () => {
  const { monthlyUsage, monthKey } = await import("../src/lib/usage");
  const { opportunityReasons } = await import("../src/lib/opportunities");
  const { copierMatches, searchTerm } = await import("../src/lib/copier-filters");
  const usage = monthlyUsage([
    { readAt: "2026-11-15T15:00:00Z", total: 1000, black: 800, color: 200 },
    { readAt: "2026-12-15T15:00:00Z", total: 1400, black: 1000, color: null },
  ]);
  assert.equal(monthKey("2026-12-15T15:00:00Z"), "2026-12");
  assert.equal(usage.find((item) => item.month === "2026-11")?.total, null);
  assert.equal(usage.find((item) => item.month === "2026-12")?.total, 400);
  assert.equal(usage.find((item) => item.month === "2026-12")?.black, 200);
  assert.equal(usage.find((item) => item.month === "2026-12")?.color, null);

  const soon = opportunityReasons({ leaseEnd: "2027-02-01", lifeAct: false, lifeText: "", sizeAct: false, sizeText: "" }, "2026-12-01");
  assert.equal(soon[0]?.kind, "lease");
  assert.equal(opportunityReasons({ leaseEnd: "2027-06-01", lifeAct: false, lifeText: "", sizeAct: false, sizeText: "" }, "2026-12-01").length, 0);
  const life = opportunityReasons({ leaseEnd: "", lifeAct: true, lifeText: "82% of its rated life.", sizeAct: true, sizeText: "This office is overworking it." }, "2026-12-01");
  assert.deepEqual(life.map((item) => item.kind), ["life", "volume"]);

  const copier = { brand: "Canon", status: "ready", supplies: { black_toner: 4 }, last_seen_at: "2026-12-11T14:00:00Z" };
  assert.equal(copierMatches(copier, { brand: "Canon", status: "", toner: true, offline: false }, Date.parse("2026-12-11T14:10:00Z")), true);
  assert.equal(copierMatches(copier, { brand: "HP", status: "", toner: false, offline: false }, Date.parse("2026-12-11T14:10:00Z")), false);
  assert.equal(searchTerm("10.0.0.16"), "10.0.0.16");
  assert.equal(searchTerm("a,b%"), "a b");
});

test("a license key rejects edits, and a price move waits 30 days", async () => {
  const { generateKeyPairSync, createHmac } = await import("node:crypto");
  const { signLicense, readLicense, signTrial, readTrial, publicKeyFromPrivate } = await import("../src/lib/license-token");
  const { switchOn, trialEnd } = await import("../src/lib/plan-change");
  const { readStripeEvent } = await import("../src/lib/stripe-rest");
  const { privateKey } = generateKeyPairSync("ed25519");
  const claims = {
    v: 1 as const,
    lic: "lic_8f2k",
    company: "Smith Dental",
    plan: "Office",
    limit: 5,
    billing: "monthly" as const,
    until: "2027-01-25",
    pc: "abc",
    iat: "2026-12-11",
  };
  const token = signLicense(claims, privateKey);
  const read = readLicense(token, publicKeyFromPrivate(privateKey));
  assert.equal(read?.company, "Smith Dental");
  assert.equal(readLicense(`${token}x`, publicKeyFromPrivate(privateKey)), null);
  const parts = token.split(".");
  const edited = `${parts[0]}.${parts[1].slice(0, -1)}${parts[1].endsWith("A") ? "B" : "A"}.${parts[2]}`;
  assert.equal(readLicense(edited, publicKeyFromPrivate(privateKey)), null);
  const trial = signTrial({ v: 1, pc: "abc", start: "2026-12-11", end: "2027-01-09" }, privateKey);
  assert.equal(readTrial(trial, publicKeyFromPrivate(privateKey))?.end, "2027-01-09");
  assert.equal(readTrial(`${trial}x`, publicKeyFromPrivate(privateKey)), null);
  const soon = switchOn(new Date("2026-01-10T00:00:00Z"), new Date("2026-01-01T00:00:00Z"), "monthly");
  assert.equal(soon.toISOString().slice(0, 10), "2026-02-10");
  const later = switchOn(new Date("2026-03-15T00:00:00Z"), new Date("2026-01-01T00:00:00Z"), "monthly");
  assert.equal(later.toISOString().slice(0, 10), "2026-03-15");
  assert.equal(trialEnd("2026-12-11", 30), "2027-01-09");
  const payload = JSON.stringify({ id: "evt_1", type: "invoice.paid" });
  const stamp = Math.floor(Date.now() / 1000);
  const sig = createHmac("sha256", "whsec_test").update(`${stamp}.${payload}`).digest("hex");
  assert.equal(readStripeEvent(payload, `t=${stamp},v1=${sig}`, "whsec_test")?.id, "evt_1");
  assert.equal(readStripeEvent(payload, `t=${stamp},v1=nope`, "whsec_test"), null);
});

test("an office sending domain is cleaned before Resend sees it", async () => {
  const { cleanDomain } = await import("../src/lib/resend");
  assert.equal(cleanDomain(" @SmithDental.com. "), "smithdental.com");
  assert.equal(cleanDomain("not a domain"), "");
  assert.equal(cleanDomain("relay.trakori.com"), "relay.trakori.com");
});

test("an office can choose the From name recipients see", async () => {
  const { cleanFromDisplay } = await import("../src/lib/resend");
  assert.equal(cleanFromDisplay("  Front Desk  "), "Front Desk");
  assert.equal(cleanFromDisplay("A"), "");
  assert.equal(cleanFromDisplay("Bad <name>"), "Bad name");
});

test("an office can choose the name before the TraKoRi sending domain", async () => {
  const { cleanManagedFrom } = await import("../src/lib/resend");
  assert.equal(cleanManagedFrom(" FrontDesk "), "frontdesk");
  assert.equal(cleanManagedFrom("billing@trakori.com", "trakori.com"), "");
  assert.equal(cleanManagedFrom("billing@other.com", "trakori.com"), "");
  assert.equal(cleanManagedFrom("scan@"), "");
  assert.equal(cleanManagedFrom("no-reply"), "");
  assert.equal(cleanManagedFrom("bad name"), "");
});

test("a TraKoRi sending address is refused when another office already uses it", async () => {
  const { managedFromTakenBy } = await import("../src/lib/resend");
  const rows = [
    { id: "office-a", managed_from: "", from_address: "" },
    { id: "office-b", managed_from: "frontdesk", from_address: "" },
    { id: "office-c", managed_from: "", from_address: "billing@trakori.com" },
  ];
  assert.equal(managedFromTakenBy(rows, "office-a", "frontdesk", "scan", "trakori.com"), true);
  assert.equal(managedFromTakenBy(rows, "office-a", "billing", "scan", "trakori.com"), true);
  assert.equal(managedFromTakenBy(rows, "office-b", "frontdesk", "scan", "trakori.com"), false);
  assert.equal(managedFromTakenBy(rows, "office-a", "scan", "scan", "trakori.com"), false);
  assert.equal(managedFromTakenBy(rows, "office-a", "records", "scan", "trakori.com"), false);
});

test("closed-relay mail keeps the Resend id and can report the delivery event", () => {
  const send = readFileSync(new URL("../src/lib/scan-send.ts", import.meta.url), "utf8");
  const route = readFileSync(new URL("../src/app/api/host/scan-mail/route.ts", import.meta.url), "utf8");
  const resend = readFileSync(new URL("../src/lib/resend.ts", import.meta.url), "utf8");
  assert.match(send, /resend_id: emailId/);
  assert.match(send, /readScanMailEvents/);
  assert.match(send, /getResendEmail/);
  assert.match(route, /action === "status"/);
  assert.match(resend, /\/emails\/\$\{encodeURIComponent\(id\)\}/);
});

test("a driver brand matches with different spacing and case", () => {
  assert.equal(sameBrand("Konica Minolta", "  konica   minolta "), true);
  assert.equal(sameBrand("HP", "Sharp"), false);
  assert.equal(knownBrand("ricoh"), "Ricoh");
  assert.equal(knownBrand("Other"), "");
});

test("integration health keys a Savin with Ricoh and colors a failed read as drift", async () => {
  const { familyOf, cellTone, driftFingerprint } = await import("../src/lib/integration-health");
  assert.equal(familyOf("Savin", "MP 5055"), "ricoh");
  assert.equal(familyOf("HP", "E87740"), "hp");
  assert.equal(cellTone([
    { capability: "address_read", result: "pass", detail: "", ran_at: "" },
    { capability: "smtp_read", result: "pass", detail: "", ran_at: "" },
  ]), "good");
  assert.equal(cellTone([
    { capability: "address_read", result: "fail", detail: "", ran_at: "" },
    { capability: "smtp_read", result: "pass", detail: "", ran_at: "" },
  ]), "drift");
  assert.equal(cellTone([
    { capability: "address_read", result: "skip", detail: "", ran_at: "" },
  ]), "partial");
  assert.equal(driftFingerprint("dealer", "ricoh", "1.14", "address_read"), "drift:dealer:ricoh:1.14:address_read");
});

test("public pages have a canonical path and private pages stay out of search", () => {
  assert.deepEqual([...PUBLIC_PATHS], ["/", "/about", "/pricing", "/join", "/office/signup", "/field"]);
  assert.equal(absoluteUrl("/about").endsWith("/about"), true);
  const about = pageMetadata({ title: "About", description: "About TraKoRi", path: "/about" });
  assert.equal(about.alternates?.canonical, "/about");
  assert.equal(about.openGraph?.title, "About · TraKoRi");
  const image = Array.isArray(about.openGraph?.images) ? about.openGraph.images[0] : about.openGraph?.images;
  assert.equal(typeof image === "object" && image && "url" in image ? image.url : image, "/opengraph-image");
  const hidden = pageMetadata({ title: "Admin", description: "Admin", path: "/admin", index: false });
  assert.deepEqual(hidden.robots, { index: false, follow: false });
});

test("when the Field homepage is active, office pages and downloads stay closed", () => {
  assert.equal(officeSiteOpen("office"), true);
  assert.equal(officeSiteOpen("field"), false);
  assert.equal(officeSiteOpen("coming"), false);
  assert.equal(fieldSiteOpen("office"), true);
  assert.equal(fieldSiteOpen("field"), true);
  assert.equal(fieldSiteOpen("coming"), false);
  assert.deepEqual([...publicPathsFor("office")], ["/", "/about", "/pricing", "/join", "/office/signup", "/field"]);
  assert.deepEqual([...publicPathsFor("field")], ["/", "/field"]);
  assert.deepEqual([...publicPathsFor("coming")], ["/"]);
  assert.equal(isOfficePublicPath("/about"), true);
  assert.equal(isOfficePublicPath("/pricing"), true);
  assert.equal(isOfficePublicPath("/join"), true);
  assert.equal(isOfficePublicPath("/office/login"), true);
  assert.equal(isOfficePublicPath("/office/signup"), true);
  assert.equal(isOfficePublicPath("/dashboard"), true);
  assert.equal(isOfficePublicPath("/account"), true);
  assert.equal(isOfficeDownloadPath("/downloads/TraKoRi-Host-Setup.exe"), true);
  assert.equal(isOfficeDownloadPath("/downloads/TraKoRi-Host.pkg"), true);
  assert.equal(isOfficeDownloadPath("/downloads/TraKoRi-Host.zip"), true);
  assert.equal(isOfficePublicPath("/downloads/TraKoRi-Host-Setup.exe"), true);
  assert.equal(isOfficePublicPath("/field"), false);
  assert.equal(isOfficePublicPath("/downloads/TraKoRi-Field-Setup.exe"), false);
  assert.equal(isOfficePublicPath("/admin"), false);
  assert.equal(isOfficePublicPath("/login"), false);
  assert.equal(isFieldPublicPath("/field"), true);
  assert.equal(isFieldDownloadPath("/downloads/TraKoRi-Field-Setup.exe"), true);
  assert.equal(isFieldDownloadPath("/downloads/TraKoRi-Field.pkg"), true);
  assert.equal(isFieldDownloadPath("/downloads/TraKoRi-Field.zip"), true);
  assert.equal(isFieldPublicPath("/"), false);
  assert.equal(isFieldPublicPath("/admin"), false);
});

test("the office homepage stays the default and download links stay on this site or http", () => {
  assert.equal(homepageOf(""), "office");
  assert.equal(homepageOf("office"), "office");
  assert.equal(homepageOf("field"), "field");
  assert.equal(homepageOf("coming"), "coming");
  assert.equal(cleanDownloadUrl(""), "");
  assert.equal(cleanDownloadUrl("/downloads/TraKoRi-Field-Setup.exe"), "/downloads/TraKoRi-Field-Setup.exe");
  assert.equal(cleanDownloadUrl("https://example.com/TraKoRi-Host-Setup.exe"), "https://example.com/TraKoRi-Host-Setup.exe");
  assert.equal(cleanDownloadUrl("javascript:alert(1)"), null);
  assert.equal(cleanDownloadUrl("//evil.example/file.exe"), null);
  assert.equal(
    latestReleaseUrl("TraKoRi-Host-Setup.exe"),
    "https://github.com/gerardkasemba/trakori_12112026/releases/latest/download/TraKoRi-Host-Setup.exe",
  );
  assert.equal(
    latestReleaseUrl("TraKoRi-Field-Setup.exe"),
    "https://github.com/gerardkasemba/trakori_12112026/releases/latest/download/TraKoRi-Field-Setup.exe",
  );
  assert.equal(websiteDownload("TraKoRi-Host-Setup.exe"), "/downloads/TraKoRi-Host-Setup.exe");
  assert.equal(websiteDownload("TraKoRi-Host.pkg"), "/downloads/TraKoRi-Host.pkg");
  assert.equal(websiteDownload("TraKoRi-Field.pkg"), "/downloads/TraKoRi-Field.pkg");
  assert.equal(
    customerDownloadUrl("https://github.com/gerardkasemba/trakori_12112026/releases/latest/download/TraKoRi-Host-Setup.exe", "/downloads/TraKoRi-Host-Setup.exe"),
    "/downloads/TraKoRi-Host-Setup.exe",
  );
});

test("download and running counts accept only known apps and install ids", () => {
  assert.equal(appKind("office"), "office");
  assert.equal(appKind("field"), "field");
  assert.equal(appKind("dealer"), "");
  assert.equal(downloadPlatform("windows"), "windows");
  assert.equal(downloadPlatform("unix"), "unix");
  assert.equal(downloadPlatform("mac"), "");
  assert.equal(runPlatform("mac"), "mac");
  assert.equal(runPlatform("linux"), "linux");
  assert.equal(cleanInstallId("aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"), "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa");
  assert.equal(cleanInstallId("AAAAAAAA-AAAA-AAAA-AAAA-AAAAAAAAAAAA"), "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa");
  assert.equal(cleanInstallId("short"), "");
  assert.equal(cleanInstallId("not a hash"), "");
});

test("Field Tool feedback keeps a short name, a real email, and a real note", () => {
  assert.equal(cleanFeedbackName("  Pat Tech  "), "Pat Tech");
  assert.equal(cleanFeedbackEmail(""), "");
  assert.equal(cleanFeedbackEmail("pat@example.com"), "pat@example.com");
  assert.equal(cleanFeedbackEmail("not-an-email"), null);
  assert.equal(cleanFeedbackMessage("  The Kyocera pull worked.  "), "The Kyocera pull worked.");
  assert.equal(cleanFeedbackPlatform("windows"), "windows");
  assert.equal(cleanFeedbackPlatform("mac"), "mac");
  assert.equal(cleanFeedbackPlatform("unix"), "");
});

test("Field Tool sign-in cleans the email and code, and a revoked license carries its reason", async () => {
  const field = await import("../src/lib/field-keys.ts");
  assert.equal(field.cleanFieldEmail("  Pat@Example.com "), "pat@example.com");
  assert.equal(field.cleanFieldEmail(""), "");
  assert.equal(field.cleanFieldEmail("not-an-email"), "");
  assert.equal(field.cleanFieldCode("123 456"), "123456");
  assert.equal(field.cleanFieldCode("12345"), "");
  assert.equal(field.cleanRevokeReason("  Laptop \n lost "), "Laptop lost");
  assert.notEqual(field.hashFieldCode("a@example.com", "123456"), field.hashFieldCode("b@example.com", "123456"));
  const working = field.licenseOf({ email: "pat@example.com", revoked_at: null, revoked_reason: "" });
  assert.deepEqual(field.licenseBody(working), { state: "ok", email: "pat@example.com" });
  const stopped = field.licenseOf({ email: "pat@example.com", revoked_at: "2027-01-02T15:00:00Z", revoked_reason: "Key was shared" });
  assert.deepEqual(field.licenseBody(stopped), {
    state: "revoked", email: "pat@example.com", revoked_at: "2027-01-02T15:00:00Z", reason: "Key was shared",
  });
});

test("a first sign-in creates one license, and a revoked email stays revoked until the admin gives a new key", async () => {
  const field = await import("../src/lib/field-keys.ts");
  const realFetch = globalThis.fetch;
  const saved = { url: process.env.NEXT_PUBLIC_SUPABASE_URL, key: process.env.SUPABASE_SERVICE_ROLE_KEY };
  process.env.NEXT_PUBLIC_SUPABASE_URL = "http://supabase.test";
  process.env.SUPABASE_SERVICE_ROLE_KEY = "test";
  const keys: Record<string, unknown>[] = [];
  const laptops: Record<string, unknown>[] = [];
  const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
  globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input));
    const body = init?.body ? JSON.parse(String(init.body)) : null;
    if (url.pathname.endsWith("/rpc/field_code_finish")) return json(true);
    if (url.pathname.endsWith("/field_laptops")) { laptops.push(body); return json(null, 201); }
    if (init?.method === "POST") {
      keys.unshift({ id: `k${keys.length + 1}`, revoked_at: null, revoked_reason: "", ...body });
      return json(null, 201);
    }
    const email = (url.searchParams.get("email") ?? "").replace("eq.", "");
    return json(keys.filter((row) => row.email === email));
  }) as typeof fetch;
  try {
    const first = await field.finishFieldSignIn("pat@example.com", "123456");
    assert.ok(typeof first === "object" && first.license.state === "ok");
    assert.equal(keys.length, 1);
    assert.equal(keys[0]?.source, "email");
    await field.finishFieldSignIn("pat@example.com", "123456");
    assert.equal(keys.length, 1);
    assert.deepEqual(laptops.map((row) => row.key_id), ["k1", "k1"]);

    Object.assign(keys[0] ?? {}, { revoked_at: "2027-01-02T15:00:00Z", revoked_reason: "Key was shared" });
    const stopped = await field.finishFieldSignIn("pat@example.com", "123456");
    assert.ok(typeof stopped === "object" && stopped.license.state === "revoked");
    assert.equal(keys.length, 1);

    const issued = await field.issueFieldKey("pat@example.com", "admin@example.com");
    assert.ok(typeof issued === "object" && field.normalizeFieldKey(issued.key) === issued.key);
    const back = await field.finishFieldSignIn("pat@example.com", "123456");
    assert.ok(typeof back === "object" && back.license.state === "ok");
  } finally {
    globalThis.fetch = realFetch;
    if (saved.url === undefined) delete process.env.NEXT_PUBLIC_SUPABASE_URL; else process.env.NEXT_PUBLIC_SUPABASE_URL = saved.url;
    if (saved.key === undefined) delete process.env.SUPABASE_SERVICE_ROLE_KEY; else process.env.SUPABASE_SERVICE_ROLE_KEY = saved.key;
  }
});

test("Coming Soon emails keep a real address", () => {
  assert.equal(cleanComingSoonEmail("  Pat@Example.com  "), "pat@example.com");
  assert.equal(cleanComingSoonEmail("not-an-email"), null);
  assert.equal(cleanComingSoonEmail(""), null);
});

test("the Coming Soon countdown runs 30 days from December 31, 2026", () => {
  assert.equal(new Date(COMING_SOON_LAUNCH_AT).toISOString(), "2027-01-30T05:00:00.000Z");
  const start = comingSoonRemaining(Date.parse("2026-12-31T05:00:00.000Z"));
  assert.equal(start.days, 30);
  assert.equal(start.hours, 0);
  assert.equal(start.done, false);
  const later = comingSoonRemaining(Date.parse("2027-01-29T05:00:00.000Z"));
  assert.equal(later.days, 1);
  assert.equal(comingSoonRemaining(COMING_SOON_LAUNCH_AT).done, true);
});

test("the Coming Soon homepage keeps the current container and the notify form", () => {
  const page = readFileSync(new URL("../src/components/coming-soon-home.tsx", import.meta.url), "utf8");
  const form = readFileSync(new URL("../src/components/coming-soon-form.tsx", import.meta.url), "utf8");
  assert.match(page, /max-w-6xl/);
  assert.doesNotMatch(page, /max-w-3xl/);
  assert.match(page, /Coming soon/);
  assert.match(page, /Notify me|ComingSoonForm/);
  assert.match(form, /ComingSoonCountdown/);
  assert.match(form, /Get the launch email/);
  assert.match(page, /linkedin\.com\/in\/gerard-kasemba-9374a367/);
  assert.doesNotMatch(page, /—/);
  assert.doesNotMatch(form, /—/);
});

test("the Field homepage keeps the current container and the technician download", () => {
  const page = readFileSync(new URL("../src/components/field-home.tsx", import.meta.url), "utf8");
  assert.match(page, /max-w-6xl/);
  assert.match(page, /Hi, I&apos;m Gerard/);
  assert.match(page, /Download the Field Tool/);
  assert.match(page, /TraKoRi-Field-Setup\.exe/);
  assert.match(page, /TraKoRi-Field\.pkg/);
  assert.match(page, /TraKoRi-Field\.zip/);
  assert.match(page, /linkedin\.com\/in\/gerard-kasemba-9374a367/);
});

test("a check-in may include separate black and color counts", () => {
  const parsed = checkInSchema.safeParse({
    copiers: [{ local_id: "c1", total_pages: 1000, black_pages: 800, color_pages: 200 }],
  });
  assert.equal(parsed.success, true);
  if (parsed.success) {
    assert.equal(parsed.data.copiers[0]?.black_pages, 800);
    assert.equal(parsed.data.copiers[0]?.color_pages, 200);
  }
});
