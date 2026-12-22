import "server-only";

import { resendKey, resendState, sendResendEmail } from "@/lib/resend";

/** Resend and Twilio are optional. Check-in still succeeds when they are not set. */

export async function mailReady(): Promise<boolean> {
  const [{ key }, state] = await Promise.all([resendKey(), resendState()]);
  const from = (process.env.RESEND_FROM || "").trim() || state.managedAddress;
  return Boolean(key && from);
}

export function smsReady(): boolean {
  return Boolean(process.env.TWILIO_ACCOUNT_SID && process.env.TWILIO_AUTH_TOKEN && process.env.TWILIO_FROM);
}

export async function sendEmail(to: string, subject: string, text: string): Promise<boolean> {
  if (!(await mailReady())) return false;
  const state = await resendState();
  const from = (process.env.RESEND_FROM || "").trim() || state.managedAddress;
  try {
    await sendResendEmail({ from, to: [to], subject, text });
    return true;
  } catch {
    console.error("email failed");
    return false;
  }
}

export async function sendSms(to: string, body: string): Promise<boolean> {
  if (!smsReady()) return false;
  const sid = process.env.TWILIO_ACCOUNT_SID ?? "";
  const token = process.env.TWILIO_AUTH_TOKEN ?? "";
  const response = await fetch(`https://api.twilio.com/2010-04-01/Accounts/${sid}/Messages.json`, {
    method: "POST",
    headers: {
      Authorization: `Basic ${Buffer.from(`${sid}:${token}`).toString("base64")}`,
      "Content-Type": "application/x-www-form-urlencoded",
    },
    body: new URLSearchParams({ To: to, From: process.env.TWILIO_FROM ?? "", Body: body }),
  });
  if (!response.ok) console.error("text failed", response.status);
  return response.ok;
}
