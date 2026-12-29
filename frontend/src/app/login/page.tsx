"use client";

import { useMutation } from "@tanstack/react-query";
import { useState, type SubmitEvent } from "react";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/field";
import { FailureNotice } from "@/components/ui/notice";
import { api } from "@/lib/api";

export default function LoginPage() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const login = useMutation({
    mutationFn: () => api.login(email, password),
    // A full load, so nothing from an earlier session stays in memory.
    // eslint-disable-next-line @next/next/no-location-assign-relative-destination -- drops all in-memory data
    onSuccess: () => window.location.assign("/"),
  });

  function submit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    login.mutate();
  }

  return (
    <main className="mx-auto flex min-h-screen max-w-sm flex-col justify-center gap-6 px-4 py-12">
      <div className="space-y-1">
        <p className="text-sm font-medium text-brand">Koya Talent</p>
        <h1 className="text-2xl font-semibold">Sign in to Proposals</h1>
      </div>
      {login.error && <FailureNotice title="You're not signed in" error={login.error} />}
      <form onSubmit={submit} className="space-y-4">
        <Field label="Email">
          {(control) => (
            <input
              {...control}
              type="email"
              autoComplete="username"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
          )}
        </Field>
        <Field label="Password">
          {(control) => (
            <input
              {...control}
              type="password"
              autoComplete="current-password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
            />
          )}
        </Field>
        <Button type="submit" disabled={login.isPending || login.isSuccess}>
          {login.isPending || login.isSuccess ? "Signing in…" : "Sign in"}
        </Button>
      </form>
    </main>
  );
}
