"use client";

import { useState } from "react";
import { useFormStatus } from "react-dom";

export function DriverResult({
  kind,
  title,
  message,
}: {
  kind: "ok" | "bad";
  title: string;
  message: string;
}) {
  const mark = kind === "ok" ? "M15 27l7 7 15-16" : "M18 18l16 16M34 18L18 34";
  return (
    <div className={`driver-result ${kind}`} role={kind === "ok" ? "status" : "alert"}>
      <div className="driver-result-badge" aria-hidden="true">
        <svg className="driver-result-draw" viewBox="0 0 52 52">
          <circle className="ring" cx="26" cy="26" r="24" fill="none" stroke="currentColor" strokeWidth="2.5" />
          <path className="mark" d={mark} fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" />
        </svg>
      </div>
      <div>
        <p className="eyebrow">{kind === "ok" ? "In the pool" : "Not saved"}</p>
        <h2 className="text-xl font-semibold">{title}</h2>
        <p className="text-sm">{message}</p>
      </div>
    </div>
  );
}

function DriverDrop() {
  const { pending } = useFormStatus();
  const [name, setName] = useState("");
  const [over, setOver] = useState(false);
  return (
    <label className={`driver-drop${name ? " has-file" : ""}${over ? " over" : ""}${pending ? " saving" : ""}`}>
      <input
        type="file"
        name="file"
        accept=".exe,.msi,.zip,.inf"
        required
        onChange={(event) => {
          setName(event.target.files?.[0]?.name ?? "");
        }}
        onDragEnter={() => setOver(true)}
        onDragOver={() => setOver(true)}
        onDragLeave={() => setOver(false)}
        onDrop={() => setOver(false)}
      />
      <span className="driver-drop-mark" aria-hidden="true">
        <svg viewBox="0 0 24 24" className="size-6" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round">
          <path d="M12 16V5" />
          <path d="M8 8l4-4 4 4" />
          <path d="M5 19h14" />
        </svg>
      </span>
      <span className="driver-drop-copy">
        <strong>Choose a driver file</strong>
        <span>Drop it here, or click to browse. .exe, .msi, .zip, or .inf.</span>
      </span>
      <span className="driver-drop-file">{name || "No file chosen"}</span>
    </label>
  );
}

function SaveButton() {
  const { pending } = useFormStatus();
  return (
    <button className="btn btn-primary" type="submit" disabled={pending}>
      {pending ? "Saving the driver…" : "Save in the pool"}
    </button>
  );
}

export function PoolDriverForm({
  action,
  brands,
}: {
  action: (formData: FormData) => void | Promise<void>;
  brands: readonly string[];
}) {
  return (
    <form action={action} className="card grid max-w-2xl gap-4 p-6">
      <h2 className="text-lg font-semibold">Save a driver</h2>
      <label className="text-sm">Brand
        <select name="brand" className="input mt-1" required defaultValue="Ricoh">
          {brands.map((brand) => <option key={brand} value={brand}>{brand}</option>)}
        </select>
      </label>
      <label className="text-sm">Name offices will see
        <input name="label" className="input mt-1" maxLength={120} placeholder="Ricoh Universal PCL6 Driver" />
      </label>
      <DriverDrop />
      <p className="text-sm text-muted">Saving again for the same brand replaces this file. Copiers that already have their own uploaded driver are left as they are.</p>
      <SaveButton />
    </form>
  );
}
