"use client";

import { useFormStatus } from "react-dom";

export function SubmitButton({
  children,
  pending,
  className = "btn btn-primary",
}: {
  children: React.ReactNode;
  pending?: string;
  className?: string;
}) {
  const { pending: busy } = useFormStatus();
  return (
    <button type="submit" className={className} disabled={busy}>
      {busy ? (pending ?? "Saving…") : children}
    </button>
  );
}

export function Field({
  label,
  name,
  error,
  hint,
  className = "",
  ...input
}: {
  label: string;
  name: string;
  error?: string;
  hint?: string;
  className?: string;
} & React.InputHTMLAttributes<HTMLInputElement>) {
  const id = `f-${name}`;
  const described = error ? `${id}-error` : hint ? `${id}-hint` : undefined;
  return (
    <div className={className}>
      <label htmlFor={id} className="label">
        {label}
      </label>
      <input
        id={id}
        name={name}
        className={`input ${error ? "border-bad" : ""}`}
        aria-invalid={error ? true : undefined}
        aria-describedby={described}
        {...input}
      />
      {error ? (
        <p id={`${id}-error`} className="mt-1 text-sm text-bad">
          {error}
        </p>
      ) : hint ? (
        <p id={`${id}-hint`} className="mt-1 text-sm text-muted">
          {hint}
        </p>
      ) : null}
    </div>
  );
}

export function FormMessage({ message, bad = true }: { message?: string; bad?: boolean }) {
  if (!message) return null;
  return (
    <p
      role={bad ? "alert" : "status"}
      className={`rounded-lg border px-4 py-3 text-sm ${bad ? "border-bad/30 bg-bad/5 text-bad" : "border-good/30 bg-good/5 text-good"}`}
    >
      {message}
    </p>
  );
}
