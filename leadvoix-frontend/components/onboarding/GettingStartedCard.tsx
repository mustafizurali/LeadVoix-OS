"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { ArrowRight, BookOpen, Bot, CheckCircle2, PhoneCall, X } from "lucide-react";

import api from "@/lib/api/axios";

const DISMISS_KEY = "leadvoix_onboarding_dismissed";

export default function GettingStartedCard() {
  const [dismissed, setDismissed] = useState(true);
  const [agentCount, setAgentCount] = useState<number | null>(null);

  useEffect(() => {
    const isDismissed = localStorage.getItem(DISMISS_KEY) === "true";
    setDismissed(isDismissed);

    if (!isDismissed) {
      api
        .get("/agents")
        .then((res) => {
          setAgentCount(Array.isArray(res.data) ? res.data.length : 0);
        })
        .catch(() => {
          setAgentCount(null);
        });
    }
  }, []);

  if (dismissed) return null;

  const handleDismiss = () => {
    localStorage.setItem(DISMISS_KEY, "true");
    setDismissed(true);
  };

  const hasAgent = (agentCount ?? 0) > 0;

  return (
    <section
      aria-label="Client Onboarding Checklist"
      className="relative rounded-xl border border-[#7657F6]/30 bg-gradient-to-r from-[#151D32] via-[#12192E] to-[#151D32] p-5 shadow-lg"
    >
      <button
        type="button"
        onClick={handleDismiss}
        aria-label="Dismiss onboarding checklist"
        className="absolute right-4 top-4 rounded-lg p-1 text-[#94A3B8] transition hover:bg-slate-800 hover:text-[#F5F7FC]"
      >
        <X className="h-4 w-4" />
      </button>

      <div className="pr-8">
        <span className="font-mono text-[11px] font-semibold uppercase tracking-wider text-[#24C8D8]">
          Quick Start Guide
        </span>
        <h2 className="mt-1 text-base font-bold text-[#F5F7FC]">
          Launch Your First AI Voice Workflow in 3 Steps
        </h2>
        <p className="mt-1 text-xs text-[#94A3B8]">
          Configure an AI agent, ground it with your business knowledge, and run your first live telephony call.
        </p>
      </div>

      <div className="mt-4 grid gap-3 sm:grid-cols-3">
        <Link
          href="/agents"
          className="group flex items-start gap-3 rounded-lg border border-[#273449] bg-[#0E1528]/90 p-3.5 transition hover:border-[#7657F6]/60"
        >
          {hasAgent ? (
            <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-400" />
          ) : (
            <Bot className="mt-0.5 h-4 w-4 shrink-0 text-[#7657F6]" />
          )}
          <div className="min-w-0 flex-1">
            <p className="text-xs font-semibold text-[#F5F7FC] flex items-center justify-between">
              <span>1. Configure AI Agent</span>
              <ArrowRight className="h-3 w-3 text-[#94A3B8] transition group-hover:translate-x-0.5 group-hover:text-[#24C8D8]" />
            </p>
            <p className="mt-1 text-[11px] text-[#94A3B8]">
              {hasAgent
                ? `${agentCount} agent${agentCount === 1 ? "" : "s"} configured.`
                : "Set prompt, greeting, language, and voice."}
            </p>
          </div>
        </Link>

        <Link
          href="/agents"
          className="group flex items-start gap-3 rounded-lg border border-[#273449] bg-[#0E1528]/90 p-3.5 transition hover:border-[#24C8D8]/60"
        >
          <BookOpen className="mt-0.5 h-4 w-4 shrink-0 text-[#24C8D8]" />
          <div className="min-w-0 flex-1">
            <p className="text-xs font-semibold text-[#F5F7FC] flex items-center justify-between">
              <span>2. Add Knowledge Base</span>
              <ArrowRight className="h-3 w-3 text-[#94A3B8] transition group-hover:translate-x-0.5 group-hover:text-[#24C8D8]" />
            </p>
            <p className="mt-1 text-[11px] text-[#94A3B8]">
              Add FAQs, pricing, and call scripts on the Agents page.
            </p>
          </div>
        </Link>

        <Link
          href="/agent-calls"
          className="group flex items-start gap-3 rounded-lg border border-[#273449] bg-[#0E1528]/90 p-3.5 transition hover:border-emerald-500/50"
        >
          <PhoneCall className="mt-0.5 h-4 w-4 shrink-0 text-[#35D6C1]" />
          <div className="min-w-0 flex-1">
            <p className="text-xs font-semibold text-[#F5F7FC] flex items-center justify-between">
              <span>3. Test AI Call & CRM</span>
              <ArrowRight className="h-3 w-3 text-[#94A3B8] transition group-hover:translate-x-0.5 group-hover:text-[#24C8D8]" />
            </p>
            <p className="mt-1 text-[11px] text-[#94A3B8]">
              Place an outbound test call in E.164 format (+1...) and view transcripts.
            </p>
          </div>
        </Link>
      </div>
    </section>
  );
}
