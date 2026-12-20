import type React from "react";
import Link from "next/link";
import { Activity, Coins, Gauge, Sparkles, Wallet } from "lucide-react";
import {
  getCreditBalance,
  getCreditTransactions,
  getCreditPackages,
} from "~/actions/credits";
import { getUsageSummary } from "~/actions/usage";
import { TopUpOptions } from "~/components/credits/top-up-options";
import { ExportDataLink } from "~/components/account/export-data-link";
import { CreditTransactionHistory } from "~/components/credits/credit-transaction-history";

/**
 * Approved `credits_billing_minimalist` frame: page header with two actions, a
 * 3-up metric card row (balance with progress ring, usage with bar, plan with
 * badge) and the ledger below. No price, plan price or allowance is invented:
 * every number comes from the credits/usage contracts.
 */
export default async function CreditsPage() {
  const [{ credits }, { transactions }, usage, packages] = await Promise.all([
    getCreditBalance(),
    getCreditTransactions(),
    getUsageSummary(),
    getCreditPackages(),
  ]);
  const analyticsLimit = usage.monthly_video_seconds_limit;
  const usagePercent =
    analyticsLimit > 0
      ? Math.min(100, Math.round((usage.video_seconds_used / analyticsLimit) * 100))
      : 0;
  const concurrencyPercent =
    usage.max_concurrent_generations > 0
      ? Math.min(
          100,
          Math.round(
            (usage.active_generations / usage.max_concurrent_generations) * 100,
          ),
        )
      : 0;

  return (
    <div className="studio-page max-w-7xl space-y-8">
      <div className="studio-page-head">
        <div>
          <p className="studio-kicker">
            Studio workspace <span aria-hidden="true">/</span> Billing
          </p>
          <h1 className="studio-page-title">Credits &amp; billing</h1>
          <p className="studio-page-sub">
            Manage your studio balance and review every reservation, charge and
            refund against it.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <Link href="/generations" className="studio-btn-secondary">
            <Activity aria-hidden="true" className="size-4" />
            Usage history
          </Link>
          <a href="#top-up" className="studio-ws-btn is-primary">
            <Sparkles aria-hidden="true" className="size-4" />
            Buy credits
          </a>
        </div>
      </div>

      <div className="studio-metric-grid">
        <article className="studio-metric-card">
          <div className="studio-metric-top">
            <div>
              <span className="studio-metric-label">Available credits</span>
              <div className="studio-metric-value-row">
                <span className="studio-metric-value">
                  {credits.toLocaleString()}
                </span>
                <span className="studio-metric-unit">credits</span>
              </div>
              <span className="studio-metric-note">
                Every charge and refund is recorded in the ledger below.
              </span>
            </div>
            <span className="studio-metric-icon">
              <Coins aria-hidden="true" className="size-4" />
            </span>
          </div>
          <div className="studio-meter">
            <div
              className="studio-meter-fill"
              style={{ width: `${Math.min(100, concurrencyPercent)}%` }}
            />
          </div>
          <span className="studio-metric-note">
            {usage.active_generations} of {usage.max_concurrent_generations}{" "}
            concurrent jobs in use
          </span>
        </article>

        <article className="studio-metric-card">
          <div className="studio-metric-top">
            <div>
              <span className="studio-metric-label">Video this month</span>
              <div className="studio-metric-value-row">
                <span className="studio-metric-value">
                  {usage.video_seconds_used}
                  <span className="studio-metric-unit">s</span>
                </span>
              </div>
              <span className="studio-metric-note">
                Period started{" "}
                {new Date(usage.period_start).toLocaleDateString()}
              </span>
            </div>
            <span className="studio-metric-icon">
              <Gauge aria-hidden="true" className="size-4" />
            </span>
          </div>
          <div className="studio-meter">
            <div
              className="studio-meter-fill is-muted"
              style={{ width: `${usagePercent}%` }}
            />
          </div>
          <span className="studio-metric-note">
            {usagePercent}% of the {analyticsLimit}s monthly analytics limit
          </span>
        </article>

        <article className="studio-metric-card">
          <div className="studio-metric-top">
            <div>
              <span className="studio-metric-label">Current plan</span>
              <div className="studio-metric-value-row">
                <span className="studio-metric-value">{usage.plan_label}</span>
                <span className="studio-card-badge">entitlement</span>
              </div>
              <span className="studio-metric-note">
                Max movie {usage.max_project_duration_seconds}s ·{" "}
                {usage.max_concurrent_generations} concurrent jobs
              </span>
            </div>
            <span className="studio-metric-icon is-accent">
              <Wallet aria-hidden="true" className="size-4" />
            </span>
          </div>
          <div className="studio-metric-foot">
            <Link href="#top-up" className="studio-rail-link">
              Top up credits
            </Link>
            <span className="studio-metric-note">Packs never change the tier</span>
          </div>
        </article>
      </div>

      <section id="top-up" className="space-y-3">
        <div className="studio-section-head">
          <h2>Top up credits</h2>
          <span className="studio-count">
            {packages.configured ? "one-time packs" : "not configured"}
          </span>
        </div>
        <p className="studio-page-sub">
          Choose a one-time credit pack. Your balance is updated from the verified
          payment event and recorded in the credit ledger.
        </p>
        <TopUpOptions
          packages={packages.packages}
          configured={packages.configured}
          message={packages.message}
        />
      </section>

      <section className="studio-data-panel space-y-2">
        <div className="studio-section-head">
          <h2>Plan &amp; usage</h2>
          <span className="studio-count">
            {usage.active_generations}/{usage.max_concurrent_generations} active
          </span>
        </div>
        <div className="studio-metrics">
          <UsageMetric
            icon={<Gauge className="size-3.5" />}
            label="This month"
            value={`${usage.video_seconds_used}s`}
          />
          <UsageMetric
            icon={<Activity className="size-3.5" />}
            label="Active jobs"
            value={`${usage.active_generations} / ${usage.max_concurrent_generations}`}
          />
          <UsageMetric
            icon={<Coins className="size-3.5" />}
            label="Credit balance"
            value={usage.credits_balance.toLocaleString()}
          />
          <UsageMetric
            icon={<Sparkles className="size-3.5" />}
            label="Max movie length"
            value={`${usage.max_project_duration_seconds}s`}
          />
        </div>
        <p className="studio-page-sub">
          Credits pay for generation, so your balance always decides what you can
          run. The {usage.plan_label} plan sets per-movie length, concurrency and
          premium models; it does not cap you at {analyticsLimit}s per month. Failed
          jobs are excluded. Credit packs add credits but do not change your plan
          tier.
        </p>
      </section>

      <section className="studio-data-panel space-y-2">
        <div className="studio-section-head">
          <h2>Your account data</h2>
        </div>
        <p className="studio-page-sub">
          Export your V2 profile, projects, generations, assets, and credit ledger.
          Media files stay private in storage.
        </p>
        <ExportDataLink />
      </section>

      <CreditTransactionHistory transactions={transactions} />
    </div>
  );
}

function UsageMetric({
  icon,
  label,
  value,
}: {
  icon: React.ReactNode;
  label: string;
  value: string;
}) {
  return (
    <div className="studio-metric">
      {icon}
      <span className="studio-metric-value">{value}</span>
      <span className="studio-metric-label">{label}</span>
    </div>
  );
}
