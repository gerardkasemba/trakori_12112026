import { z } from "zod";

const text = (max: number) => z.string().trim().max(max).default("");
const required = (label: string, max: number) =>
  z.string().trim().min(2, `${label} is required.`).max(max, `${label} is too long.`);

export const US_STATES = [
  "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "DC", "FL", "GA", "HI", "ID", "IL", "IN", "IA", "KS", "KY", "LA",
  "ME", "MD", "MA", "MI", "MN", "MS", "MO", "MT", "NE", "NV", "NH", "NJ", "NM", "NY", "NC", "ND", "OH", "OK", "OR",
  "PA", "RI", "SC", "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV", "WI", "WY",
] as const;

export const BRANDS = ["Canon", "HP", "Konica Minolta", "Kyocera", "Lexmark", "Ricoh", "Sharp", "Toshiba", "Xerox", "Other"] as const;

const address = {
  address_line1: text(160),
  address_line2: text(160),
  city: text(80),
  region: text(80),
  postal_code: z.string().trim().max(20).regex(/^[0-9A-Za-z -]*$/, "ZIP code has characters it cannot have.").default(""),
  country: z.string().trim().max(60).default("US"),
};

const phone = z.string().trim().max(40).regex(/^[0-9+().\-\s xX]*$/, "Phone number has characters it cannot have.").default("");

export const dealerJoinSchema = z
  .object({
    company_name: required("Company name", 120),
    contact_name: required("Your name", 120),
    email: z.email("Enter a valid email address.").max(254),
    phone,
    website: z
      .string()
      .trim()
      .max(200)
      .refine((value) => value === "" || /^(https?:\/\/)?[a-z0-9.-]+\.[a-z]{2,}(\/.*)?$/i.test(value), "Enter a website like example.com.")
      .default(""),
    ...address,
    brands: z.array(z.enum(BRANDS)).max(BRANDS.length).default([]),
    copiers_under_contract: z
      .union([z.literal(""), z.coerce.number().int().min(0).max(1_000_000)])
      .transform((value) => (value === "" ? null : value)),
    password: z.string().min(10, "Use at least 10 characters.").max(128),
    password_again: z.string(),
    agree: z.literal("on", { error: "Please accept the dealer terms." }),
    // Bots fill every field; people never see this one.
    company_fax: z.string().max(0).default(""),
  })
  .refine((form) => form.password === form.password_again, {
    path: ["password_again"],
    message: "The two passwords are different.",
  });

export const clientSchema = z.object({
  business_name: required("Business name", 160),
  contact_name: text(120),
  email: z.union([z.literal(""), z.email("Enter a valid email address.").max(254)]).default(""),
  phone,
  ...address,
  contract_number: text(80),
  copier_limit: z.coerce.number().int("Copiers must be a whole number.").min(1, "At least 1 copier.").max(500, "At most 500 copiers."),
  notes: text(4000),
  status: z.enum(["active", "paused"]).default("active"),
});

export type FieldErrors = Partial<Record<string, string>>;

/** The first message for each field, for showing under the inputs. */
export function fieldErrors(error: z.ZodError): FieldErrors {
  const out: FieldErrors = {};
  for (const issue of error.issues) {
    const key = String(issue.path[0] ?? "form");
    if (!out[key]) out[key] = issue.message;
  }
  return out;
}

/** FormData as a plain object; repeated names become arrays. */
export function formObject(form: FormData, arrays: string[] = []): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const [key, value] of form.entries()) {
    if (typeof value !== "string") continue;
    if (arrays.includes(key)) {
      out[key] = [...((out[key] as string[]) ?? []), value];
    } else {
      out[key] = value;
    }
  }
  for (const key of arrays) out[key] ??= [];
  return out;
}

// What an office host may send. Sizes are capped so one PC cannot fill the database.
const line = z.object({
  text: z.string().max(400),
  act: z.boolean().default(false),
  supply: z.string().max(60).optional(),
  days: z.number().int().min(0).max(10000).optional(),
});
const short = (max: number) => z.string().max(max).default("");

export const checkInSchema = z.object({
  host: z
    .object({
      computer_name: short(120),
      version: short(40),
      platform: short(40),
      complete: z.boolean().optional(),
    })
    .default({ computer_name: "", version: "", platform: "" }),
  copiers: z
    .array(
      z.object({
        local_id: z.string().min(1).max(120),
        serial_number: short(80),
        brand: short(60),
        model: short(120),
        ip_address: short(64),
        mac_address: short(40),
        share_name: short(120),
        status: short(80),
        total_pages: z.number().int().min(0).max(1e12).nullable().default(null),
        black_pages: z.number().int().min(0).max(1e12).nullable().optional().default(null),
        color_pages: z.number().int().min(0).max(1e12).nullable().optional().default(null),
        needs_action: z.boolean().default(false),
        in_service: short(20),
        lease_end: short(20),
        supplies: z.record(z.string().max(60), z.number().int().min(-3).max(100).nullable()).default({}),
        monitor: z
          .object({
            read_at: z.number().min(1_262_304_000).max(4_102_444_800).optional(),
            meters: z.array(z.object({ label: z.string().max(60), pages: z.number().int().min(0) })).max(16).default([]),
            alerts: z.array(z.object({ severity: z.string().max(20), text: z.string().max(200) })).max(40).default([]),
            history: z
              .array(z.object({ severity: z.string().max(20).optional(), text: z.string().max(200).optional(), at: z.number().optional() }))
              .max(40)
              .default([]),
            paper: z
              .array(z.object({ name: z.string().max(80), label: z.string().max(80), percent: z.number().nullable() }))
              .max(12)
              .default([]),
            codes: z.array(z.string().max(40)).max(20).default([]),
            firmware: short(80),
            uptime: short(60),
            restarts: z.number().int().min(0).max(1e6).default(0),
            security: z.array(z.string().max(200)).max(12).default([]),
            scans: z
              .object({
                today: z.number().int().min(0).default(0),
                failed: z.number().int().min(0).default(0),
                oldest: z.string().max(40).default(""),
              })
              .default({ today: 0, failed: 0, oldest: "" }),
            forecast: z.array(z.object({ label: z.string().max(60), days: z.string().max(40) })).max(12).default([]),
          })
          .default({
            meters: [],
            alerts: [],
            history: [],
            paper: [],
            codes: [],
            firmware: "",
            uptime: "",
            restarts: 0,
            security: [],
            scans: { today: 0, failed: 0, oldest: "" },
            forecast: [],
          }),
        prediction: z
          .object({
            history: z.string().max(400).optional(),
            toner: z.array(line).max(12).optional(),
            parts: z.array(line).max(12).optional(),
            life: line.optional(),
            size: line.optional(),
            lease: line.optional(),
            reliability: z.string().max(400).optional(),
          })
          .default({}),
      }),
    )
    .max(200),
});

export type CheckIn = z.infer<typeof checkInSchema>;

export const pairSchema = z.object({
  code: z.string().max(40),
  computer_name: short(120),
  version: short(40),
  platform: short(40),
});
