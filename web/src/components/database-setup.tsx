export function databaseNotReady(error: { code?: string; message?: string } | null | undefined): boolean {
  if (!error) return false;
  return (
    error.code === "42P01" ||
    error.code === "PGRST204" ||
    error.code === "PGRST205" ||
    /does not exist|schema cache|column/i.test(error.message ?? "")
  );
}

export function DatabaseSetup() {
  return (
    <p className="rounded-lg border border-warn/40 bg-warn/10 px-4 py-3 text-sm">
      This part of the account is not in the database yet. In the Supabase SQL editor, run
      the files in supabase/migrations in name order, then reload.
    </p>
  );
}
