import type { NextRequest } from "next/server";
import { callerIp, readJson, reply } from "@/lib/host-api";
import {
  cleanFeedbackEmail,
  cleanFeedbackMessage,
  cleanFeedbackName,
  cleanFeedbackPlatform,
  cleanFeedbackVersion,
  saveFieldFeedback,
} from "@/lib/field-feedback";
import { tooMany } from "@/lib/rate-limit";

export const dynamic = "force-dynamic";

/** A technician leaving Field Tool feedback. No address book, copier, or password. */
export async function POST(request: NextRequest) {
  if (tooMany(`field-feedback:${callerIp(request)}`, 12, 60 * 60_000)) {
    return reply(429, { status: "rate_limited", message: "Too many tries. Wait, then try again." });
  }
  const body = (await readJson(request)) as {
    name?: string;
    email?: string;
    message?: string;
    platform?: string;
    version?: string;
  } | null;
  const message = cleanFeedbackMessage(body?.message);
  const email = cleanFeedbackEmail(body?.email);
  if (message.length < 8) {
    return reply(400, { status: "bad_request", message: "Write a little more so we know what happened." });
  }
  if (email == null) {
    return reply(400, { status: "bad_request", message: "Enter an email address, or leave it blank." });
  }
  const saved = await saveFieldFeedback({
    name: cleanFeedbackName(body?.name),
    email,
    message,
    platform: cleanFeedbackPlatform(body?.platform),
    version: cleanFeedbackVersion(body?.version),
  });
  if (saved === "missing") {
    return reply(503, { status: "unavailable", message: "Feedback is not set up yet." });
  }
  if (saved !== "ok") {
    return reply(503, { status: "unavailable", message: "The feedback could not be saved." });
  }
  return reply(200, { status: "ok" });
}
