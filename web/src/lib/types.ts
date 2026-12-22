// Row shapes from supabase/migrations. Keep in step with the SQL.

export type DealerStatus = "pending" | "active" | "suspended";

export type Dealer = {
  id: string;
  company_name: string;
  contact_name: string;
  email: string;
  phone: string;
  address_line1: string;
  address_line2: string;
  city: string;
  region: string;
  postal_code: string;
  country: string;
  website: string;
  brands: string[];
  copiers_under_contract: number | null;
  status: DealerStatus;
  approved_at: string | null;
  supply_ship_days?: number;
  created_at: string;
};

export type Client = {
  id: string;
  dealer_id: string;
  business_name: string;
  contact_name: string;
  email: string;
  phone: string;
  address_line1: string;
  address_line2: string;
  city: string;
  region: string;
  postal_code: string;
  country: string;
  contract_number: string;
  copier_limit: number;
  notes: string;
  status: "active" | "paused";
  billing_day?: number;
  billing_terms?: unknown;
  access_code_hint: string | null;
  access_code_expires_at: string | null;
  access_code_used_at: string | null;
  created_at: string;
};

export type Host = {
  id: string;
  client_id: string;
  computer_name: string;
  host_version: string;
  platform: string;
  last_ip: string;
  copier_count: number;
  over_limit: boolean;
  paired_at: string;
  last_seen_at: string | null;
  revoked_at: string | null;
  revoked_reason: string;
};

export type PredictionLine = { text: string; act: boolean; supply?: string; days?: number };

export type CopierMonitor = {
  read_at?: number;
  meters?: { label: string; pages: number }[];
  alerts?: { severity: string; text: string }[];
  history?: { severity?: string; text?: string; at?: number }[];
  paper?: { name: string; label: string; percent: number | null }[];
  codes?: string[];
  firmware?: string;
  uptime?: string;
  restarts?: number;
  security?: string[];
  scans?: { today?: number; failed?: number; oldest?: string | number | null };
  forecast?: { label: string; days: string }[];
};

export type CopierPrediction = {
  history?: string;
  toner?: PredictionLine[];
  parts?: PredictionLine[];
  life?: PredictionLine;
  size?: PredictionLine;
  lease?: PredictionLine;
  reliability?: string;
};

export type Copier = {
  id: string;
  client_id: string;
  host_id: string | null;
  local_id: string;
  serial_number: string;
  brand: string;
  model: string;
  ip_address: string;
  mac_address: string;
  share_name: string;
  status: string;
  total_pages: number | null;
  black_pages?: number | null;
  color_pages?: number | null;
  alert_count: number;
  needs_action: boolean;
  supplies: Record<string, number | null>;
  monitor: CopierMonitor;
  prediction: CopierPrediction;
  in_service: string;
  lease_end: string;
  location?: string;
  asset_tag?: string;
  installed_on?: string | null;
  dealer_notes?: string;
  opportunity_contacted?: boolean;
  opportunity_notes?: string;
  first_seen_at: string;
  last_seen_at: string;
};

export type CopierReading = {
  id: number;
  copier_id: string;
  read_at: string;
  total_pages: number | null;
  status: string;
  meters: { label: string; pages: number }[];
  supplies: Record<string, number | null>;
  alerts: { severity: string; text: string }[];
};
