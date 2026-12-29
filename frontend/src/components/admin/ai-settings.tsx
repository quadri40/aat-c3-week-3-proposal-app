"use client";

import { useQuery } from "@tanstack/react-query";
import { AdminOnly } from "@/components/admin/admin-only";
import { ModelForm } from "@/components/admin/model-form";
import { Button } from "@/components/ui/button";
import { FailureNotice, Notice } from "@/components/ui/notice";
import { api, keys, type AiSettings as Settings } from "@/lib/api";
import { formatTime, PROVIDER } from "@/lib/labels";

export function AiSettings() {
  return (
    <AdminOnly>
      <h1 className="text-2xl font-semibold">AI settings</h1>
      <Loaded />
    </AdminOnly>
  );
}

function Loaded() {
  const settings = useQuery({ queryKey: keys.aiSettings, queryFn: api.aiSettings, refetchOnMount: "always" });
  if (settings.error) {
    return (
      <FailureNotice
        title="The settings didn't load"
        error={settings.error}
        action={<Button onClick={() => settings.refetch()}>Try again</Button>}
      />
    );
  }
  if (!settings.data) return <p className="text-muted">Loading…</p>;
  return (
    <div className="space-y-8">
      {settings.data.simulated && (
        <Notice tone="info" title="The AI is simulated on this server">
          <p>Drafts are sample text, so these choices have no effect yet.</p>
        </Notice>
      )}
      <Spending spend={settings.data.spend} />
      <Providers providers={settings.data.providers} />
      <section className="space-y-4">
        <h2 className="text-lg font-semibold">Models</h2>
        <p className="max-w-prose">
          Changes apply from the next request. The backup takes over when the main model&apos;s provider can&apos;t
          answer, and the draft then says so.
        </p>
        {settings.data.tasks.map((task) => (
          <ModelForm key={`${task.task}-${task.updated_at}`} setting={task} settings={settings.data} />
        ))}
      </section>
    </div>
  );
}

const usd = (value: number) =>
  new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" }).format(value);

function Spending({ spend }: { spend: Settings["spend"] }) {
  const reached = spend.today_usd >= spend.daily_cap_usd || spend.total_usd >= spend.total_cap_usd;
  return (
    <section className="space-y-4">
      <h2 className="text-lg font-semibold">Spending</h2>
      {reached && (
        <Notice tone="danger" title="The spending limit has been reached">
          <p>The AI is off until the day ends (midnight UTC) or the limit is raised on the server.</p>
        </Notice>
      )}
      <dl className="grid gap-4 sm:grid-cols-2">
        <Amount label="Today" spent={spend.today_usd} cap={spend.daily_cap_usd} />
        <Amount label="In total" spent={spend.total_usd} cap={spend.total_cap_usd} />
      </dl>
      {spend.estimated_usd > 0 && (
        <p className="text-sm text-muted">
          {usd(spend.estimated_usd)} of the total is a high estimate, for calls that never answered and may still be
          charged.
        </p>
      )}
    </section>
  );
}

function Amount({ label, spent, cap }: { label: string; spent: number; cap: number }) {
  return (
    <div className="rounded-md border border-line bg-surface px-4 py-3">
      <dt className="text-sm text-muted">{label}</dt>
      <dd>
        <span className="text-xl font-semibold">{usd(spent)}</span> of {usd(cap)}
      </dd>
    </div>
  );
}

function Providers({ providers }: { providers: Settings["providers"] }) {
  return (
    <section className="space-y-4">
      <h2 className="text-lg font-semibold">Providers</h2>
      <ul className="divide-y divide-line rounded-md border border-line bg-surface">
        {providers.map((provider) => (
          <li key={provider.name} className="flex flex-wrap justify-between gap-x-6 gap-y-1 px-4 py-3">
            <span className="font-medium">{PROVIDER[provider.name] ?? provider.name}</span>
            <ProviderState provider={provider} />
          </li>
        ))}
      </ul>
    </section>
  );
}

function ProviderState({ provider }: { provider: Settings["providers"][number] }) {
  if (!provider.has_key) return <span className="text-warn">No API key, so it isn&apos;t used</span>;
  if (provider.paused_until) {
    return (
      <span className="text-danger">
        Paused until {formatTime(provider.paused_until)} after {provider.failures} failures ({provider.last_error})
      </span>
    );
  }
  if (provider.failures > 0) {
    return (
      <span className="text-warn">
        Last request failed ({provider.last_error})
      </span>
    );
  }
  return <span className="text-muted">Working</span>;
}
