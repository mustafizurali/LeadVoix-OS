"use client";

import React, { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertCircle, CheckCircle2, CreditCard, Loader2, ShieldAlert, Zap } from "lucide-react";

import DashboardLayout from "@/modules/dashboard/components/DashboardLayout";
import { DangerButton, PageContainer, PageHeader, PrimaryButton, StatusBadge } from "@/components/crm";
import {
  cancelSubscription,
  createSubscription,
  CreateSubscriptionResponse,
  getCurrentSubscription,
  getSubscriptionHistory,
  verifySubscriptionPayment,
  VerifyPaymentPayload,
} from "@/modules/billing/api/billingApi";
import { getErrorMessage } from "@/lib/api/errors";
import { useAuthStore } from "@/modules/auth/store/authStore";

const PLANS: Array<{
  key: "starter" | "growth" | "scale";
  label: string;
  price: string;
  agents: string;
  minutes: string;
}> = [
  { key: "starter", label: "Starter", price: "$129/mo", agents: "1 active agent", minutes: "300 min/mo" },
  { key: "growth", label: "Professional", price: "$299/mo", agents: "3 active agents", minutes: "1,000 min/mo" },
  { key: "scale", label: "Scale", price: "$699/mo", agents: "10 active agents", minutes: "2,500 min/mo" },
];

interface RazorpayInstance {
  open: () => void;
  on: (event: string, handler: (response: { error?: { description?: string } }) => void) => void;
}

declare global {
  interface Window {
    Razorpay?: new (options: Record<string, unknown>) => RazorpayInstance;
  }
}

function loadRazorpayCheckoutScript(): Promise<boolean> {
  if (typeof window === "undefined") return Promise.resolve(false);
  if (window.Razorpay) return Promise.resolve(true);

  return new Promise((resolve) => {
    const existing = document.querySelector<HTMLScriptElement>(
      'script[src="https://checkout.razorpay.com/v1/checkout.js"]'
    );
    if (existing) {
      if (existing.dataset.rzpState === "loaded") {
        resolve(Boolean(window.Razorpay));
        return;
      }
      if (existing.dataset.rzpState === "loading") {
        existing.addEventListener("load", () => resolve(Boolean(window.Razorpay)), { once: true });
        existing.addEventListener("error", () => resolve(false), { once: true });
        return;
      }
      existing.remove();
    }

    const script = document.createElement("script");
    script.src = "https://checkout.razorpay.com/v1/checkout.js";
    script.async = true;
    script.dataset.rzpState = "loading";
    script.onload = () => {
      script.dataset.rzpState = "loaded";
      resolve(Boolean(window.Razorpay));
    };
    script.onerror = () => {
      script.dataset.rzpState = "failed";
      script.remove();
      resolve(false);
    };
    document.body.appendChild(script);
  });
}

export default function BillingPage() {
  const queryClient = useQueryClient();
  const user = useAuthStore((state) => state.user);
  const canManageBilling = user?.role === "owner" || user?.role === "admin";

  const [statusMessage, setStatusMessage] = useState("");
  const [errorMessage, setErrorMessage] = useState("");
  const [fallbackCheckoutUrl, setFallbackCheckoutUrl] = useState<string | null>(null);
  const [isCheckoutOpen, setIsCheckoutOpen] = useState(false);

  const {
    data: current,
    isLoading,
    isError,
    error,
  } = useQuery({
    queryKey: ["subscription-current"],
    queryFn: getCurrentSubscription,
  });

  const { data: history = [], isLoading: isLoadingHistory } = useQuery({
    queryKey: ["subscription-history"],
    queryFn: getSubscriptionHistory,
  });

  const verifyMutation = useMutation({
    mutationFn: (payload: VerifyPaymentPayload) => verifySubscriptionPayment(payload),
    onSuccess: (res) => {
      setIsCheckoutOpen(false);
      setFallbackCheckoutUrl(null);
      setErrorMessage("");
      setStatusMessage(res.detail || "Subscription verified and activated.");
      queryClient.invalidateQueries({ queryKey: ["subscription-current"] });
      queryClient.invalidateQueries({ queryKey: ["subscription-history"] });
    },
    onError: (err) => {
      setIsCheckoutOpen(false);
      setStatusMessage("");
      setErrorMessage(getErrorMessage(err, "Payment verification failed."));
    },
  });

  const launchRazorpayCheckout = async (res: CreateSubscriptionResponse) => {
    setFallbackCheckoutUrl(null);
    if (!res.razorpay_key_id || !res.razorpay_subscription_id) {
      if (res.short_url) {
        setFallbackCheckoutUrl(res.short_url);
        setStatusMessage("Subscription created. Complete payment using the Razorpay checkout link below.");
      } else {
        setStatusMessage(
          `Subscription created (${res.plan.toUpperCase()}, status: ${res.status}). Complete Razorpay checkout to activate.`
        );
      }
      return;
    }

    const loaded = await loadRazorpayCheckoutScript();
    if (!loaded || !window.Razorpay) {
      if (res.short_url) {
        setFallbackCheckoutUrl(res.short_url);
        setErrorMessage("Razorpay Checkout SDK could not load. Use the hosted checkout link below.");
      } else {
        setErrorMessage("Unable to load Razorpay Checkout SDK. Please try again.");
      }
      return;
    }

    setIsCheckoutOpen(true);
    const rzp = new window.Razorpay({
      key: res.razorpay_key_id,
      subscription_id: res.razorpay_subscription_id,
      name: "LeadVoix OS",
      description: `${res.plan.toUpperCase()} Plan Subscription`,
      prefill: {
        name: user?.name || "",
        email: user?.email || "",
      },
      handler: (paymentResponse: VerifyPaymentPayload) => {
        verifyMutation.mutate(paymentResponse);
      },
      modal: {
        ondismiss: () => {
          setIsCheckoutOpen(false);
          setStatusMessage("Checkout closed before payment completion.");
        },
      },
    });

    rzp.on("payment.failed", (failure) => {
      setIsCheckoutOpen(false);
      setStatusMessage("");
      setErrorMessage(failure?.error?.description || "Razorpay payment failed. Please try again.");
    });

    rzp.open();
  };

  const subscribeMutation = useMutation({
    mutationFn: (plan: "starter" | "growth" | "scale") => createSubscription(plan),
    onSuccess: async (res) => {
      setErrorMessage("");
      queryClient.invalidateQueries({ queryKey: ["subscription-current"] });
      queryClient.invalidateQueries({ queryKey: ["subscription-history"] });
      await launchRazorpayCheckout(res);
    },
    onError: (err) => {
      setIsCheckoutOpen(false);
      setStatusMessage("");
      setErrorMessage(getErrorMessage(err, "Failed to initiate subscription."));
    },
  });

  const cancelMutation = useMutation({
    mutationFn: () => cancelSubscription(true),
    onSuccess: () => {
      setErrorMessage("");
      setStatusMessage("Subscription scheduled for cancellation at the end of the current billing period.");
      queryClient.invalidateQueries({ queryKey: ["subscription-current"] });
      queryClient.invalidateQueries({ queryKey: ["subscription-history"] });
    },
    onError: (err) => {
      setStatusMessage("");
      setErrorMessage(getErrorMessage(err, "Failed to cancel subscription."));
    },
  });

  const agentPct = current
    ? Math.min(100, Math.round((current.agents_used / Math.max(1, current.plan_details.max_agents)) * 100))
    : 0;
  const minutePct = current
    ? Math.min(100, Math.round((current.minutes_used / Math.max(1, current.plan_details.max_minutes)) * 100))
    : 0;

  return (
    <DashboardLayout>
      <PageContainer>
        <PageHeader
          title="Billing & Subscription"
          subtitle="Manage your organization plan, monthly voice minutes, and Razorpay billing history."
          badge="Razorpay"
        />

        {statusMessage && (
          <div className="flex items-center gap-2.5 rounded-xl border border-emerald-500/20 bg-emerald-500/10 px-4 py-3 text-xs text-emerald-300">
            <CheckCircle2 className="h-4 w-4 shrink-0" />
            <span>{statusMessage}</span>
          </div>
        )}

        {fallbackCheckoutUrl && (
          <div className="flex items-center justify-between gap-3 rounded-xl border border-[#24C8D8]/30 bg-[#24C8D8]/10 px-4 py-3 text-xs text-[#F5F7FC]">
            <span>Continue payment on Razorpay&apos;s hosted checkout page:</span>
            <a
              href={fallbackCheckoutUrl}
              target="_blank"
              rel="noopener noreferrer"
              className="rounded-lg bg-[#7657F6] px-3 py-1.5 font-semibold text-white hover:bg-[#6846ed]"
            >
              Open Razorpay Checkout
            </a>
          </div>
        )}

        {(errorMessage || isError) && (
          <div className="flex items-center gap-2.5 rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3 text-xs text-red-200">
            <AlertCircle className="h-4 w-4 shrink-0 text-red-400" />
            <span>{errorMessage || getErrorMessage(error, "Unable to load billing information.")}</span>
          </div>
        )}

        {isLoading ? (
          <div className="rounded-2xl border border-[#273449] bg-[#151D32] p-8 animate-pulse space-y-4">
            <div className="h-6 w-48 rounded bg-slate-800" />
            <div className="h-24 rounded bg-[#0E1528]" />
          </div>
        ) : current ? (
          <>
            {/* Current Plan & Usage */}
            <div className="grid gap-6 lg:grid-cols-12">
              <section className="lg:col-span-5 rounded-2xl border border-[#273449] bg-[#151D32] p-6 space-y-4">
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-2">
                    <CreditCard className="h-4 w-4 text-[#7657F6]" />
                    <h2 className="text-base font-bold text-[#F5F7FC]">Current Plan</h2>
                  </div>
                  <StatusBadge
                    status={current.is_expired ? "expired" : current.subscription?.status || "active"}
                    type="lead"
                  />
                </div>

                <div>
                  <p className="text-2xl font-black text-[#F5F7FC]">{current.plan_details.name}</p>
                  <p className="text-xs text-[#94A3B8]">
                    ${current.plan_details.price_usd}/month · Up to {current.plan_details.max_agents} active agents ·{" "}
                    {current.plan_details.max_minutes} min/month
                  </p>
                </div>

                {current.subscription?.current_period_end && (
                  <p className="text-xs text-[#94A3B8]">
                    Current period ends:{" "}
                    <span className="font-mono text-[#F5F7FC]">
                      {new Date(current.subscription.current_period_end).toLocaleDateString()}
                    </span>
                  </p>
                )}

                {canManageBilling &&
                  current.subscription &&
                  ["active", "created", "past_due"].includes(current.subscription.status) &&
                  !current.subscription.cancel_at_period_end && (
                    <div className="pt-2">
                      <DangerButton
                        onClick={() => cancelMutation.mutate()}
                        disabled={cancelMutation.isPending}
                      >
                        {cancelMutation.isPending ? "Cancelling..." : "Cancel at Period End"}
                      </DangerButton>
                    </div>
                  )}

                {current.subscription?.cancel_at_period_end && (
                  <div className="flex items-center gap-2 rounded-lg border border-amber-500/30 bg-amber-500/10 p-2.5 text-xs text-amber-200">
                    <ShieldAlert className="h-4 w-4 shrink-0" />
                    <span>Scheduled to cancel at end of current billing cycle.</span>
                  </div>
                )}
              </section>

              <section className="lg:col-span-7 rounded-2xl border border-[#273449] bg-[#151D32] p-6 space-y-5">
                <div className="flex items-center gap-2">
                  <Zap className="h-4 w-4 text-[#24C8D8]" />
                  <h2 className="text-base font-bold text-[#F5F7FC]">Monthly Usage</h2>
                </div>

                <div className="space-y-4 text-xs">
                  <div>
                    <div className="mb-1.5 flex justify-between">
                      <span className="text-[#94A3B8]">Active AI Voice Agents</span>
                      <span className="font-mono text-[#F5F7FC]">
                        {current.agents_used} / {current.plan_details.max_agents}
                      </span>
                    </div>
                    <div className="h-2.5 rounded-full bg-[#0E1528] overflow-hidden">
                      <div className="h-full bg-[#7657F6]" style={{ width: `${agentPct}%` }} />
                    </div>
                  </div>

                  <div>
                    <div className="mb-1.5 flex justify-between">
                      <span className="text-[#94A3B8]">Voice Minutes Used (This Month)</span>
                      <span className="font-mono text-[#F5F7FC]">
                        {current.minutes_used} / {current.plan_details.max_minutes} min
                      </span>
                    </div>
                    <div className="h-2.5 rounded-full bg-[#0E1528] overflow-hidden">
                      <div className="h-full bg-[#24C8D8]" style={{ width: `${minutePct}%` }} />
                    </div>
                  </div>
                </div>
              </section>
            </div>

            {/* Upgrade / Plan Selection */}
            <section className="rounded-2xl border border-[#273449] bg-[#151D32] p-6 space-y-4">
              <h2 className="text-base font-bold text-[#F5F7FC]">Available Plans</h2>
              <div className="grid gap-4 md:grid-cols-3">
                {PLANS.map((plan) => {
                  const isCurrent =
                    current.plan === plan.key &&
                    current.subscription?.status === "active" &&
                    !current.is_expired;
                  return (
                    <div
                      key={plan.key}
                      className={`rounded-xl border p-5 flex flex-col justify-between ${
                        isCurrent ? "border-[#7657F6] bg-[#0E1528]" : "border-[#273449] bg-[#0E1528]/60"
                      }`}
                    >
                      <div className="space-y-1.5">
                        <p className="text-xs font-bold uppercase tracking-wider text-[#24C8D8]">{plan.label}</p>
                        <p className="text-2xl font-black text-[#F5F7FC]">{plan.price}</p>
                        <p className="text-xs text-[#94A3B8]">{plan.agents}</p>
                        <p className="text-xs text-[#94A3B8]">{plan.minutes}</p>
                      </div>
                      <div className="mt-5">
                        {canManageBilling ? (
                          <PrimaryButton
                            onClick={() => subscribeMutation.mutate(plan.key)}
                            disabled={
                              subscribeMutation.isPending ||
                              verifyMutation.isPending ||
                              isCheckoutOpen ||
                              isCurrent
                            }
                            className="w-full justify-center"
                          >
                            {subscribeMutation.isPending || verifyMutation.isPending ? (
                              <Loader2 className="h-3.5 w-3.5 animate-spin" />
                            ) : isCurrent ? (
                              "Current Plan"
                            ) : (
                              `Select ${plan.label}`
                            )}
                          </PrimaryButton>
                        ) : (
                          <p className="text-[11px] text-[#94A3B8]">Owner/Admin required to change plan</p>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            </section>

            {/* Billing History */}
            <section className="rounded-2xl border border-[#273449] bg-[#151D32] p-6 space-y-4">
              <h2 className="text-base font-bold text-[#F5F7FC]">Subscription &amp; Billing History</h2>
              {isLoadingHistory ? (
                <p className="text-xs text-[#94A3B8]">Loading billing history...</p>
              ) : history.length === 0 ? (
                <p className="text-xs text-[#94A3B8]">No Razorpay subscription records yet.</p>
              ) : (
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead className="border-b border-[#273449] text-[#94A3B8]">
                      <tr>
                        <th className="py-2 pr-4">Plan</th>
                        <th className="py-2 pr-4">Status</th>
                        <th className="py-2 pr-4">Provider ID</th>
                        <th className="py-2 pr-4">Created</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[#273449]/60 text-[#F5F7FC]">
                      {history.map((item) => (
                        <tr key={item.id}>
                          <td className="py-2.5 pr-4 font-semibold uppercase">{item.plan}</td>
                          <td className="py-2.5 pr-4">{item.status}</td>
                          <td className="py-2.5 pr-4 font-mono text-[#94A3B8]">
                            {item.provider_subscription_id || "—"}
                          </td>
                          <td className="py-2.5 pr-4 text-[#94A3B8]">
                            {new Date(item.created_at).toLocaleDateString()}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          </>
        ) : null}
      </PageContainer>
    </DashboardLayout>
  );
}
