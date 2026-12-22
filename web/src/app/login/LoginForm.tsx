"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { Button, ErrorText, Input, Label } from "@/components/ui";
import { api, ApiError } from "@/lib/api";

export default function LoginForm() {
  const router = useRouter();
  const [login, setLogin] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await api("/auth/login", { body: { login, password } });
      router.replace("/leads");
    } catch (err) {
      setError((err as ApiError).message);
      setBusy(false);
    }
  }

  return (
    <form onSubmit={submit} className="w-full max-w-sm rounded-2xl border border-line bg-white p-8 shadow-sm">
      <div className="mb-6 flex items-center gap-2.5">
        <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-brand font-bold text-white">CC</span>
        <div>
          <div className="text-lg font-bold">Sign in to CUG CRM</div>
          <div className="text-sm text-muted">Use the login your admin gave you</div>
        </div>
      </div>
      <label className="mb-4 block">
        <Label>Email or mobile number</Label>
        <Input value={login} onChange={(e) => setLogin(e.target.value)} autoComplete="username" required autoFocus />
      </label>
      <label className="mb-5 block">
        <Label>Password</Label>
        <Input type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" required />
      </label>
      <ErrorText>{error}</ErrorText>
      <Button variant="primary" className="mt-4 w-full" disabled={busy}>
        {busy ? "Signing in…" : "Sign in"}
      </Button>
    </form>
  );
}
