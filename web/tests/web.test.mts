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
