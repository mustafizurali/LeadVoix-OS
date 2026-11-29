"use client";

import React, { Suspense, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { AlertCircle, ArrowLeft, CheckCircle2, Loader2, Lock } from "lucide-react";

import LeadVoixLogo from "@/components/brand/LeadVoixLogo";
import { resetPassword } from "@/modules/auth/api/authApi";
import { getErrorMessage } from "@/lib/api/errors";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";

function ResetPasswordForm() {
  const searchParams = useSearchParams();
  const token = searchParams?.get("token") || "";

  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [successMessage, setSuccessMessage] = useState("");

  const handleSubmit = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    if (!token) {
      setError("Reset token is missing. Please request a new password reset link.");
      return;
    }
    if (newPassword.length < 8) {
      setError("Password must be at least 8 characters long.");
      return;
    }
    if (newPassword !== confirmPassword) {
      setError("Passwords do not match.");
      return;
    }

    try {
      setSubmitting(true);
      setError("");
      const result = await resetPassword(token, newPassword);
      setSuccessMessage(
        result.message || "Password has been reset successfully. You can now sign in."
      );
    } catch (err) {
      setError(getErrorMessage(err, "Unable to reset password. The link may have expired."));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Card className="w-full max-w-md border border-slate-800/80 bg-[#151D32]/95 text-[#F5F7FC] shadow-2xl shadow-black/60 backdrop-blur-md">
      <CardHeader className="space-y-1.5 pb-6">
        <CardTitle className="text-2xl font-bold tracking-tight text-[#F5F7FC]">
          Choose New Password
        </CardTitle>
        <CardDescription className="text-sm text-[#AAB4CC]">
          Set a strong password (minimum 8 characters) for your LeadVoix OS account.
        </CardDescription>
      </CardHeader>

      <CardContent>
        {error && (
          <div
            role="alert"
            className="mb-5 flex items-start gap-3 rounded-xl border border-red-500/30 bg-red-500/10 p-3.5 text-xs text-red-200"
          >
            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-red-400" />
            <span>{error}</span>
          </div>
        )}

        {successMessage ? (
          <div className="space-y-4">
            <div
              role="status"
              className="flex items-start gap-3 rounded-xl border border-[#35D6C1]/30 bg-[#35D6C1]/10 p-4 text-xs text-[#35D6C1]"
            >
              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{successMessage}</span>
            </div>
            <Link
              href="/login"
              className="block w-full rounded-lg bg-[#7657F6] py-2.5 text-center text-sm font-medium text-white transition hover:bg-[#6846ed]"
            >
              Sign In Now
            </Link>
          </div>
        ) : (
          <form onSubmit={handleSubmit} className="space-y-4">
            <div className="space-y-2">
              <Label
                htmlFor="new-password"
                className="text-xs font-semibold uppercase tracking-wider text-[#AAB4CC]"
              >
                New Password
              </Label>
              <div className="relative">
                <Lock className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-[#6F7D9E]" />
                <Input
                  id="new-password"
                  type="password"
                  value={newPassword}
                  onChange={(e) => setNewPassword(e.target.value)}
                  placeholder="••••••••"
                  disabled={submitting}
                  required
                  minLength={8}
                  className="h-10 rounded-lg border-slate-700/80 bg-[#0E1528] pl-9 text-[#F5F7FC] placeholder:text-[#6F7D9E] focus-visible:border-[#7657F6] focus-visible:ring-1 focus-visible:ring-[#7657F6]"
                />
              </div>
            </div>

            <div className="space-y-2">
              <Label
                htmlFor="confirm-password"
                className="text-xs font-semibold uppercase tracking-wider text-[#AAB4CC]"
              >
                Confirm Password
              </Label>
              <div className="relative">
                <Lock className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-[#6F7D9E]" />
                <Input
                  id="confirm-password"
                  type="password"
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                  placeholder="••••••••"
                  disabled={submitting}
                  required
                  minLength={8}
                  className="h-10 rounded-lg border-slate-700/80 bg-[#0E1528] pl-9 text-[#F5F7FC] placeholder:text-[#6F7D9E] focus-visible:border-[#7657F6] focus-visible:ring-1 focus-visible:ring-[#7657F6]"
                />
              </div>
            </div>

            <Button
              type="submit"
              disabled={submitting || !token}
              className="w-full h-10 rounded-lg bg-[#7657F6] text-white font-medium hover:bg-[#6846ed] cursor-pointer disabled:opacity-50"
            >
              {submitting ? (
                <span className="flex items-center justify-center gap-2">
                  <Loader2 className="h-4 w-4 animate-spin" />
                  Updating password...
                </span>
              ) : (
                "Update Password"
              )}
            </Button>
          </form>
        )}
      </CardContent>
    </Card>
  );
}

export default function ResetPasswordPage() {
  return (
    <main className="relative min-h-screen flex flex-col justify-between bg-[#0B1020] text-[#F5F7FC] selection:bg-[#7657F6]/30 px-4 py-6 sm:px-6 sm:py-8 overflow-x-hidden font-sans">
      <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(ellipse_80%_50%_at_50%_-15%,rgba(118,87,246,0.18),rgba(11,16,32,0))]" />

      <header className="relative z-10 mx-auto flex w-full max-w-5xl items-center justify-between pb-6">
        <LeadVoixLogo size="md" href="/" />
        <Link
          href="/login"
          className="inline-flex items-center gap-1.5 text-xs sm:text-sm font-medium text-[#AAB4CC] transition-colors hover:text-[#24C8D8]"
        >
          <ArrowLeft className="h-3.5 w-3.5" />
          Back to Sign In
        </Link>
      </header>

      <div className="relative z-10 flex flex-1 items-center justify-center py-4">
        <Suspense
          fallback={
            <div className="h-80 w-full max-w-md animate-pulse rounded-2xl border border-slate-800/80 bg-[#151D32]/80" />
          }
        >
          <ResetPasswordForm />
        </Suspense>
      </div>

      <footer className="relative z-10 mx-auto w-full max-w-5xl pt-6 text-center text-xs text-[#AAB4CC]/50">
        &copy; {new Date().getFullYear()} LeadVoix AI Inc. All rights reserved.
      </footer>
    </main>
  );
}
