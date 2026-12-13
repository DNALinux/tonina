import { useState } from "react";
import type { FormEvent } from "react";
import { Dna } from "lucide-react";
import { api } from "../lib/api";
import type { User } from "../lib/types";
import { Button } from "./ui/Button";
import { Input } from "./ui/Input";
import { Spinner } from "./ui/Spinner";

interface LoginPageProps {
  onSuccess: (data: { user: User; csrfToken: string }) => void;
}

export function LoginPage({ onSuccess }: LoginPageProps) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const data = await api.login(username.trim(), password);
      onSuccess(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sign in failed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-gradient-to-br from-slate-950 via-slate-900 to-emerald-950 px-4">
      <div className="w-full max-w-sm rounded-xl border border-slate-800 bg-slate-900/80 p-8 shadow-2xl backdrop-blur">
        <div className="mb-6 flex items-center gap-3">
          <div className="rounded-lg bg-emerald-500/10 p-2">
            <Dna className="h-7 w-7 text-emerald-400" />
          </div>
          <div>
            <h1 className="text-lg font-semibold text-slate-100">DNALinux</h1>
            <p className="text-xs text-slate-400">Bioinformatics workspace</p>
          </div>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4">
          <label className="block space-y-1.5">
            <span className="text-xs font-medium text-slate-300">Username</span>
            <Input
              value={username}
              onChange={(event) => setUsername(event.target.value)}
              autoComplete="username"
              autoFocus
              required
              className="border-slate-700 bg-slate-950/70 text-slate-100"
            />
          </label>
          <label className="block space-y-1.5">
            <span className="text-xs font-medium text-slate-300">Password</span>
            <Input
              type="password"
              value={password}
              onChange={(event) => setPassword(event.target.value)}
              autoComplete="current-password"
              required
              className="border-slate-700 bg-slate-950/70 text-slate-100"
            />
          </label>

          {error ? (
            <p
              role="alert"
              className="rounded-md border border-red-900 bg-red-950/60 px-3 py-2 text-xs text-red-300"
            >
              {error}
            </p>
          ) : null}

          <Button type="submit" className="w-full" disabled={busy}>
            {busy ? <Spinner /> : null}
            {busy ? "Signing in…" : "Sign in"}
          </Button>
        </form>

        <p className="mt-5 text-[11px] leading-relaxed text-slate-500">
          Research workspace. Tool output is validated; the assistant never invents
          results.
        </p>
      </div>
    </div>
  );
}
