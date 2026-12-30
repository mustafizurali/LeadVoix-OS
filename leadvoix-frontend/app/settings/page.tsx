"use client";

import { useEffect, useState } from "react";
import { Bell, Moon, LogOut, CheckCircle2, User, Building2, Lock, AlertCircle, Users } from "lucide-react";

import DashboardLayout from "@/modules/dashboard/components/DashboardLayout";
import { tokenStorage } from "@/lib/api/tokenStorage";
import { useAuthStore } from "@/modules/auth/store/authStore";
import { getMe, updateMe, changePassword } from "@/modules/auth/api/authApi";
import {
  getCurrentOrganization,
  createOrganization,
  updateCurrentOrganization,
  getOrganizationMembers,
  Organization,
} from "@/modules/organization/api/organizationApi";
import { User as AuthUser } from "@/modules/auth/types/auth.types";
import { getErrorMessage } from "@/lib/api/errors";
import {
  PageContainer,
  PageHeader,
  PrimaryButton,
  DangerButton,
} from "@/components/crm";

const EMAIL_NOTIFICATIONS_KEY = "leadvoix_email_notifications";
const TASK_REMINDERS_KEY = "leadvoix_task_reminders";
const THEME_KEY = "leadvoix_theme";

export default function SettingsPage() {
  const { user, setUser, logout } = useAuthStore();
  const [emailNotifications, setEmailNotifications] = useState(true);
  const [taskReminders, setTaskReminders] = useState(true);
  const [theme, setTheme] = useState("dark");
  const [saved, setSaved] = useState(false);

  const [profileName, setProfileName] = useState("");
  const [profileSaving, setProfileSaving] = useState(false);
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [passwordSaving, setPasswordSaving] = useState(false);

  const [organization, setOrganization] = useState<Organization | null>(null);
  const [orgNameInput, setOrgNameInput] = useState("");
  const [orgSaving, setOrgSaving] = useState(false);
  const [members, setMembers] = useState<AuthUser[]>([]);

  const [statusMessage, setStatusMessage] = useState("");
  const [errorMessage, setErrorMessage] = useState("");

  useEffect(() => {
    const savedEmailNotifications = localStorage.getItem(EMAIL_NOTIFICATIONS_KEY);
    const savedTaskReminders = localStorage.getItem(TASK_REMINDERS_KEY);
    const savedTheme = localStorage.getItem(THEME_KEY);

    if (savedEmailNotifications !== null) {
      setEmailNotifications(savedEmailNotifications === "true");
    }

    if (savedTaskReminders !== null) {
      setTaskReminders(savedTaskReminders === "true");
    }

    if (savedTheme) {
      setTheme(savedTheme);
    }

    const loadAccountData = async () => {
      try {
        const me = await getMe();
        setUser(me);
        setProfileName(me.name || "");
        if (me.organization_id) {
          const [org, orgMembers] = await Promise.all([
            getCurrentOrganization(),
            getOrganizationMembers(),
          ]);
          setOrganization(org);
          setOrgNameInput(org.name);
          setMembers(orgMembers);
        }
      } catch {
        // Keep hydrated fallback if offline or unassigned
      }
    };
    loadAccountData();
  }, [setUser]);

  const handleProfileSave = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMessage("");
    setStatusMessage("");
    if (!profileName.trim()) {
      setErrorMessage("Name cannot be empty.");
      return;
    }
    try {
      setProfileSaving(true);
      const updated = await updateMe(profileName.trim());
      setUser(updated);
      setProfileName(updated.name || "");
      setStatusMessage("Profile updated successfully.");
    } catch (err) {
      setErrorMessage(getErrorMessage(err, "Failed to update profile."));
    } finally {
      setProfileSaving(false);
    }
  };

  const handlePasswordChange = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMessage("");
    setStatusMessage("");
    if (newPassword.length < 8) {
      setErrorMessage("New password must be at least 8 characters.");
      return;
    }
    try {
      setPasswordSaving(true);
      const res = await changePassword(currentPassword, newPassword);
      setCurrentPassword("");
      setNewPassword("");
      setStatusMessage(res.message || "Password updated successfully.");
    } catch (err) {
      setErrorMessage(getErrorMessage(err, "Failed to update password."));
    } finally {
      setPasswordSaving(false);
    }
  };

  const handleOrganizationSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMessage("");
    setStatusMessage("");
    if (!orgNameInput.trim()) {
      setErrorMessage("Organization name cannot be empty.");
      return;
    }
    try {
      setOrgSaving(true);
      if (organization) {
        const updated = await updateCurrentOrganization(orgNameInput.trim());
        setOrganization(updated);
        setOrgNameInput(updated.name);
        setStatusMessage("Organization updated successfully.");
      } else {
        const created = await createOrganization(orgNameInput.trim());
        setOrganization(created);
        setOrgNameInput(created.name);
        const me = await getMe();
        setUser(me);
        const orgMembers = await getOrganizationMembers();
        setMembers(orgMembers);
        setStatusMessage("Organization created successfully.");
      }
    } catch (err) {
      setErrorMessage(getErrorMessage(err, "Failed to save organization."));
    } finally {
      setOrgSaving(false);
    }
  };

  const handleSave = () => {
    localStorage.setItem(EMAIL_NOTIFICATIONS_KEY, String(emailNotifications));
    localStorage.setItem(TASK_REMINDERS_KEY, String(taskReminders));
    localStorage.setItem(THEME_KEY, theme);

    setSaved(true);
    window.setTimeout(() => {
      setSaved(false);
    }, 2500);
  };

  const handleLogout = () => {
    logout();
    tokenStorage.removeToken();
    window.location.href = "/login";
  };

  return (
    <DashboardLayout>
      <PageContainer>
        <PageHeader
          title="Account Settings & Preferences"
          subtitle="Configure system notifications, workspace preferences, and security access."
          badge="Preferences"
        />

        {saved && (
          <div className="flex items-center gap-2.5 rounded-xl border border-emerald-500/20 bg-emerald-500/10 px-4 py-3 text-sm text-emerald-400">
            <CheckCircle2 className="h-4 w-4 shrink-0" />
            <span>Preferences updated and saved to local profile.</span>
          </div>
        )}

        {statusMessage && (
          <div className="flex items-center gap-2.5 rounded-xl border border-emerald-500/20 bg-emerald-500/10 px-4 py-3 text-sm text-emerald-400">
            <CheckCircle2 className="h-4 w-4 shrink-0" />
            <span>{statusMessage}</span>
          </div>
        )}

        {errorMessage && (
          <div className="flex items-center gap-2.5 rounded-xl border border-red-500/30 bg-red-500/10 px-4 py-3 text-sm text-red-200">
            <AlertCircle className="h-4 w-4 shrink-0 text-red-400" />
            <span>{errorMessage}</span>
          </div>
        )}

        <div className="grid gap-8 lg:grid-cols-12">
          {/* Main Preferences */}
          <div className="space-y-6 lg:col-span-8">
            {/* Profile & Password */}
            <section className="rounded-xl border border-[#273449] bg-[#151D32] p-6 shadow-sm space-y-6">
              <div className="flex items-center gap-2.5 border-b border-[#273449] pb-4">
                <User className="h-4 w-4 text-[#7657F6]" />
                <div>
                  <h2 className="text-base font-semibold text-[#F5F7FC]">User Profile</h2>
                  <p className="text-xs text-[#94A3B8]">Update your display name and account password.</p>
                </div>
              </div>

              <form onSubmit={handleProfileSave} className="flex flex-col sm:flex-row gap-3 items-end">
                <div className="flex-1 w-full">
                  <label className="mb-1.5 block text-xs font-semibold uppercase tracking-wider text-[#94A3B8]">
                    Full Name
                  </label>
                  <input
                    type="text"
                    value={profileName}
                    onChange={(e) => setProfileName(e.target.value)}
                    className="w-full rounded-lg border border-[#273449] bg-[#0E1528] px-3.5 py-2.5 text-sm text-[#F5F7FC] outline-none focus:border-[#7657F6]"
                  />
                </div>
                <PrimaryButton type="submit" disabled={profileSaving}>
                  {profileSaving ? "Saving..." : "Save Name"}
                </PrimaryButton>
              </form>

              <form onSubmit={handlePasswordChange} className="border-t border-[#273449] pt-5 space-y-3">
                <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-[#94A3B8]">
                  <Lock className="h-3.5 w-3.5 text-[#24C8D8]" />
                  <span>Change Password</span>
                </div>
                <div className="grid gap-3 sm:grid-cols-2">
                  <input
                    type="password"
                    placeholder="Current password"
                    value={currentPassword}
                    onChange={(e) => setCurrentPassword(e.target.value)}
                    className="rounded-lg border border-[#273449] bg-[#0E1528] px-3.5 py-2.5 text-sm text-[#F5F7FC] outline-none focus:border-[#7657F6]"
                  />
                  <input
                    type="password"
                    placeholder="New password (min 8 chars)"
                    value={newPassword}
                    onChange={(e) => setNewPassword(e.target.value)}
                    className="rounded-lg border border-[#273449] bg-[#0E1528] px-3.5 py-2.5 text-sm text-[#F5F7FC] outline-none focus:border-[#7657F6]"
                  />
                </div>
                <div className="flex justify-end">
                  <PrimaryButton type="submit" disabled={passwordSaving}>
                    {passwordSaving ? "Updating..." : "Update Password"}
                  </PrimaryButton>
                </div>
              </form>
            </section>

            {/* Organization Management */}
            <section className="rounded-xl border border-[#273449] bg-[#151D32] p-6 shadow-sm space-y-5">
              <div className="flex items-center gap-2.5 border-b border-[#273449] pb-4">
                <Building2 className="h-4 w-4 text-[#24C8D8]" />
                <div>
                  <h2 className="text-base font-semibold text-[#F5F7FC]">Organization Management</h2>
                  <p className="text-xs text-[#94A3B8]">
                    {organization
                      ? `Plan: ${organization.plan.toUpperCase()} · Slug: ${organization.slug}`
                      : "Create an organization workspace to manage CRM and AI voice agents."}
                  </p>
                </div>
              </div>

              <form onSubmit={handleOrganizationSubmit} className="flex flex-col sm:flex-row gap-3 items-end">
                <div className="flex-1 w-full">
                  <label className="mb-1.5 block text-xs font-semibold uppercase tracking-wider text-[#94A3B8]">
                    Organization Name
                  </label>
                  <input
                    type="text"
                    value={orgNameInput}
                    onChange={(e) => setOrgNameInput(e.target.value)}
                    disabled={!!organization && user?.role !== "owner" && user?.role !== "admin"}
                    className="w-full rounded-lg border border-[#273449] bg-[#0E1528] px-3.5 py-2.5 text-sm text-[#F5F7FC] outline-none focus:border-[#7657F6] disabled:opacity-60"
                  />
                </div>
                {(!organization || user?.role === "owner" || user?.role === "admin") && (
                  <PrimaryButton type="submit" disabled={orgSaving}>
                    {orgSaving ? "Saving..." : organization ? "Rename Org" : "Create Org"}
                  </PrimaryButton>
                )}
              </form>

              {members.length > 0 && (
                <div className="border-t border-[#273449] pt-4 space-y-2">
                  <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-[#94A3B8]">
                    <Users className="h-3.5 w-3.5 text-[#35D6C1]" />
                    <span>Organization Members ({members.length})</span>
                  </div>
                  <div className="divide-y divide-[#273449]/60 rounded-lg border border-[#273449] bg-[#0E1528]">
                    {members.map((member) => (
                      <div key={member.id} className="flex items-center justify-between px-3.5 py-2.5 text-xs">
                        <div>
                          <p className="font-medium text-[#F5F7FC]">{member.name || member.email}</p>
                          <p className="text-[#94A3B8]">{member.email}</p>
                        </div>
                        <span className="rounded-md bg-[#151D32] px-2 py-0.5 font-mono text-[11px] text-[#24C8D8]">
                          {member.role}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </section>
            {/* Notifications */}
            <section className="rounded-xl border border-[#273449] bg-[#151D32] p-6 shadow-sm">
              <div className="mb-6 flex items-center gap-2.5 border-b border-[#273449] pb-4">
                <Bell className="h-4 w-4 text-[#7657F6]" />
                <div>
                  <h2 className="text-base font-semibold text-[#F5F7FC]">
                    Notification Dispatch
                  </h2>
                  <p className="text-xs text-[#94A3B8]">
                    Control how LeadVoix OS alerts you of new leads and activities.
                  </p>
                </div>
              </div>

              <div className="space-y-5">
                <div className="flex items-center justify-between gap-4">
                  <div>
                    <h3 className="text-sm font-medium text-[#F5F7FC]">
                      Email Alerts
                    </h3>
                    <p className="mt-0.5 text-xs text-[#94A3B8]">
                      Receive automated notifications when an AI agent completes a qualified call.
                    </p>
                  </div>

                  <button
                    type="button"
                    onClick={() => setEmailNotifications((current) => !current)}
                    aria-pressed={emailNotifications}
                    className={`relative h-6 w-11 rounded-full transition ${
                      emailNotifications ? "bg-[#7657F6]" : "bg-[#273449]"
                    }`}
                  >
                    <span
                      className={`absolute top-1 h-4 w-4 rounded-full bg-white transition ${
                        emailNotifications ? "left-6" : "left-1"
                      }`}
                    />
                  </button>
                </div>

                <div className="flex items-center justify-between gap-4 border-t border-[#273449] pt-4">
                  <div>
                    <h3 className="text-sm font-medium text-[#F5F7FC]">
                      Task Reminders
                    </h3>
                    <p className="mt-0.5 text-xs text-[#94A3B8]">
                      Daily summaries of pending follow-ups and SLA milestones.
                    </p>
                  </div>

                  <button
                    type="button"
                    onClick={() => setTaskReminders((current) => !current)}
                    aria-pressed={taskReminders}
                    className={`relative h-6 w-11 rounded-full transition ${
                      taskReminders ? "bg-[#7657F6]" : "bg-[#273449]"
                    }`}
                  >
                    <span
                      className={`absolute top-1 h-4 w-4 rounded-full bg-white transition ${
                        taskReminders ? "left-6" : "left-1"
                      }`}
                    />
                  </button>
                </div>
              </div>
            </section>

            {/* Appearance */}
            <section className="rounded-xl border border-[#273449] bg-[#151D32] p-6 shadow-sm">
              <div className="mb-6 flex items-center gap-2.5 border-b border-[#273449] pb-4">
                <Moon className="h-4 w-4 text-[#24C8D8]" />
                <div>
                  <h2 className="text-base font-semibold text-[#F5F7FC]">
                    Interface Appearance
                  </h2>
                  <p className="text-xs text-[#94A3B8]">
                    High-contrast dark mode optimized for enterprise CRM dashboards.
                  </p>
                </div>
              </div>

              <div>
                <label className="mb-1.5 block text-xs font-semibold uppercase tracking-wider text-[#94A3B8]">
                  Color Theme
                </label>
                <select
                  value={theme}
                  onChange={(e) => setTheme(e.target.value)}
                  className="w-full max-w-xs rounded-lg border border-[#273449] bg-[#0E1528] px-3.5 py-2.5 text-sm text-[#F5F7FC] outline-none transition focus:border-[#7657F6]"
                >
                  <option value="dark">Enterprise Dark (Default)</option>
                  <option value="system">Follow System Preferences</option>
                </select>
              </div>

              <div className="mt-6 flex justify-end">
                <PrimaryButton onClick={handleSave}>
                  Save Preferences
                </PrimaryButton>
              </div>
            </section>
          </div>

          {/* Account Profile Sidebar */}
          <div className="space-y-6 lg:col-span-4">
            <section className="rounded-xl border border-[#273449] bg-[#151D32] p-5 shadow-sm">
              <div className="flex items-center gap-3 border-b border-[#273449] pb-4">
                <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-[#7657F6]/10 border border-[#7657F6]/20 text-[#7657F6]">
                  <User className="h-5 w-5" />
                </div>
                <div>
                  <h3 className="font-semibold text-[#F5F7FC]">
                    {user?.name || "Operator"}
                  </h3>
                  <p className="font-mono text-xs text-[#94A3B8]">
                    {user?.email || "Authenticated Operator"}
                  </p>
                </div>
              </div>

              <div className="mt-4 space-y-3 text-xs">
                <div className="flex justify-between py-1">
                  <span className="text-[#94A3B8]">Role</span>
                  <span className="font-semibold text-[#F5F7FC]">{user?.role || "Administrator"}</span>
                </div>
                <div className="flex justify-between py-1 border-t border-[#273449]/60">
                  <span className="text-[#94A3B8]">Organization ID</span>
                  <span className="font-mono text-[#24C8D8]">
                    {user?.organization_id ? `#${user.organization_id}` : "Unassigned"}
                  </span>
                </div>
                <div className="flex justify-between py-1 border-t border-[#273449]/60">
                  <span className="text-[#94A3B8]">Security Level</span>
                  <span className="font-medium text-emerald-400">Enterprise Verified</span>
                </div>
              </div>

              <div className="mt-6 border-t border-[#273449] pt-4">
                <DangerButton
                  onClick={handleLogout}
                  className="w-full justify-center"
                >
                  <LogOut className="h-4 w-4" />
                  Sign Out of Session
                </DangerButton>
              </div>
            </section>
          </div>
        </div>
      </PageContainer>
    </DashboardLayout>
  );
}
