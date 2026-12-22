import { copierFilterOf, type CopierFilter } from "@/lib/copier-filters";

export function CopierFilterForm({
  action,
  brands,
  statuses,
  query,
  hidden,
}: {
  action: string;
  brands: string[];
  statuses: string[];
  query: { brand?: string; status?: string; toner?: string; offline?: string };
  hidden?: Record<string, string>;
}) {
  const current: CopierFilter = copierFilterOf(query);
  const formId = action.replace(/[^a-z0-9]+/gi, "-");
  return (
    <form action={action} className="flex flex-wrap items-end gap-2">
      {Object.entries(hidden ?? {}).map(([key, value]) => (
        <input key={key} type="hidden" name={key} value={value} />
      ))}
      <div>
        <label htmlFor={`${formId}-brand`} className="label">Brand</label>
        <select id={`${formId}-brand`} name="brand" defaultValue={current.brand} className="input w-auto">
          <option value="">All brands</option>
          {brands.map((brand) => (
            <option key={brand} value={brand}>{brand}</option>
          ))}
        </select>
      </div>
      <div>
        <label htmlFor={`${formId}-status`} className="label">Status</label>
        <select id={`${formId}-status`} name="status" defaultValue={current.status} className="input w-auto">
          <option value="">Any status</option>
          {statuses.map((status) => (
            <option key={status} value={status}>{status}</option>
          ))}
        </select>
      </div>
      <label className="flex min-h-11 items-center gap-2 text-sm font-medium">
        <input type="checkbox" name="toner" value="1" defaultChecked={current.toner} className="size-4" />
        Low toner
      </label>
      <label className="flex min-h-11 items-center gap-2 text-sm font-medium">
        <input type="checkbox" name="offline" value="1" defaultChecked={current.offline} className="size-4" />
        Offline
      </label>
      <button type="submit" className="btn btn-secondary">Filter</button>
    </form>
  );
}
