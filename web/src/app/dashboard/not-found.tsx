import Link from "next/link";

export default function NotFound() {
  return (
    <div className="card mx-auto max-w-lg p-10 text-center">
      <h1 className="text-2xl font-semibold">Not in your account</h1>
      <p className="mt-2 text-muted">That client or copier does not exist, or belongs to another dealer.</p>
      <Link href="/dashboard" className="btn btn-primary mt-6">
        Back to clients
      </Link>
    </div>
  );
}
