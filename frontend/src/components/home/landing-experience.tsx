"use client";

import Link from "next/link";
import { SiteHeader } from "@/components/layout/site-header";
import { SiteFooter } from "@/components/layout/site-footer";
import { ArrowRight, Check, FileText, Globe2, Search, SlidersHorizontal } from "lucide-react";
import { useI18n } from "@/lib/i18n/context";

export function LandingExperience() {
  const { dict } = useI18n();

  const steps = [
    { id: "ingest", label: dict.landing.path1Title, icon: FileText },
    { id: "configure", label: dict.landing.path2Title, icon: SlidersHorizontal },
    { id: "answer", label: dict.landing.path3Title, icon: Search },
    { id: "publish", label: dict.landing.path4Title, icon: Globe2 },
  ];

  const proofPoints = [dict.landing.proofPoint1, dict.landing.proofPoint2];

  return (
    <div className="flex min-h-screen flex-col bg-background text-foreground">
      <SiteHeader />

      <main id="main-content" className="flex-1">
        {/* Clean, lightweight hero — zero WebGL or heavy animations */}
        <section className="border-b border-border/60">
          <div className="mx-auto max-w-4xl px-4 py-16 text-center sm:px-6 sm:py-24 lg:px-10">
            <h1 className="hero-display font-semibold tracking-tight text-foreground">
              {dict.landing.heroHeadline}
            </h1>
            <p className="mx-auto mt-5 max-w-2xl text-[15px] text-muted-foreground sm:text-base">
              {dict.landing.heroSubhead}
            </p>

            <div className="mt-8 flex flex-col items-center justify-center gap-3 sm:flex-row">
              <Link
                href="/register"
                className="inline-flex h-11 w-full items-center justify-center gap-2 rounded-lg bg-primary px-6 text-sm font-semibold text-primary-foreground shadow-sm transition-colors hover:bg-primary/90 sm:w-auto"
              >
                {dict.landing.primaryCta}
                <ArrowRight className="h-4 w-4 rtl:rotate-180" aria-hidden="true" />
              </Link>
              <Link
                href="#how-it-works"
                className="inline-flex h-11 w-full items-center justify-center rounded-lg border border-border bg-card px-6 text-sm font-medium text-foreground transition-colors hover:bg-muted/70 sm:w-auto"
              >
                {dict.landing.secondaryCta}
              </Link>
            </div>

            <ul className="mx-auto mt-10 flex flex-col items-center justify-center gap-3 text-[13px] text-muted-foreground sm:flex-row sm:gap-8">
              {proofPoints.map((point) => (
                <li key={point} className="flex items-center gap-2">
                  <Check className="h-3.5 w-3.5 shrink-0 text-signal" strokeWidth={2.5} aria-hidden="true" />
                  <span>{point}</span>
                </li>
              ))}
            </ul>
          </div>
        </section>

        {/* Simple 4-step workflow */}
        <section id="how-it-works" className="border-b border-border/60 bg-card/30">
          <div className="mx-auto w-full max-w-wide px-4 py-14 sm:px-6 lg:px-10">
            <div className="mx-auto max-w-2xl text-center">
              <p className="eyebrow">{dict.landing.pathEyebrow}</p>
              <h2 className="section-title mt-2 font-semibold text-foreground">
                {dict.landing.pathTitle}
              </h2>
            </div>

            <ol className="mt-10 grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
              {steps.map((step, index) => {
                const Icon = step.icon;
                return (
                  <li
                    key={step.id}
                    className="flex items-center gap-3.5 rounded-xl border border-border/70 bg-card p-4"
                  >
                    <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-border/70 bg-muted/40 text-foreground">
                      <Icon className="h-4 w-4" aria-hidden="true" />
                    </div>
                    <div className="min-w-0">
                      <div className="text-[11px] font-mono text-muted-foreground">0{index + 1}</div>
                      <div className="text-sm font-medium text-foreground">{step.label}</div>
                    </div>
                  </li>
                );
              })}
            </ol>
          </div>
        </section>

        {/* Compact CTA */}
        <section>
          <div className="mx-auto w-full max-w-wide px-4 py-12 sm:px-6 lg:px-10">
            <div className="on-onyx rounded-2xl bg-onyx px-6 py-10 text-center sm:px-12 sm:py-12">
              <h2 className="section-title mx-auto max-w-2xl font-semibold text-white">
                {dict.landing.ctaHeadline}
              </h2>
              <p className="mx-auto mt-3 max-w-lg text-sm text-white/60">{dict.landing.ctaSubtitle}</p>
              <Link
                href="/register"
                className="mt-6 inline-flex h-11 w-full items-center justify-center gap-2 rounded-lg bg-volt px-6 text-sm font-semibold text-volt-foreground transition-[filter] hover:brightness-95 sm:w-auto"
              >
                {dict.landing.primaryCta}
                <ArrowRight className="h-4 w-4 rtl:rotate-180" aria-hidden="true" />
              </Link>
            </div>
          </div>
        </section>
      </main>

      <SiteFooter />
    </div>
  );
}
