import "server-only";

import { createAdminClient } from "@/lib/supabase/admin";
import { knownBrand, sameBrand } from "@/lib/driver-brands";

export type PoolDriver = {
  brand: string;
  label: string;
  filename: string;
  storage_path: string;
  bytes: number;
  updated_at: string;
};

const BUCKET = "driver-pool";

export async function listPoolDrivers(): Promise<PoolDriver[]> {
  const { data, error } = await createAdminClient()
    .from("driver_pool")
    .select("brand, label, filename, storage_path, bytes, updated_at")
    .order("brand");
  if (error) throw error;
  return (data ?? []) as PoolDriver[];
}

export function findPoolDriver(rows: PoolDriver[], brand: string): PoolDriver | undefined {
  return rows.find((row) => sameBrand(row.brand, brand));
}

export async function signedPoolUrl(path: string): Promise<string> {
  const { data, error } = await createAdminClient().storage.from(BUCKET).createSignedUrl(path, 60 * 20);
  if (error || !data?.signedUrl) throw error ?? new Error("The driver file could not be opened.");
  return data.signedUrl;
}

export function poolBrand(value: string): string {
  return knownBrand(value);
}

export { BUCKET };
