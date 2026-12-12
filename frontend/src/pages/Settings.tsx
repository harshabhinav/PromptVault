import React, { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { motion, AnimatePresence } from "framer-motion";
import {
  Key, Eye, EyeOff, Save, Trash2, CheckCircle2, AlertCircle, RefreshCw,
  ShieldCheck, ExternalLink, Sparkles, LogOut, UserCheck, AlertTriangle, X
} from "lucide-react";
import { Card, CardHeader, CardTitle, CardDescription, CardContent } from "../components/ui/Card";
import { Button } from "../components/ui/Button";
import { Input, Label } from "../components/ui/Input";
import { Badge } from "../components/ui/Badge";
import { settingsApi, ApiKeyStatus } from "../services/api";
import { PROMPTVAULT_EXTENSION_STORE_URL } from "../config";
import { useAuth } from "../context/AuthContext";
import { LogoutModal } from "../components/LogoutModal";

type TestResult = { success: boolean; message: string };

export const Settings: React.FC = () => {
  const navigate = useNavigate();
  const { user, signOut } = useAuth();

  const queryClient = useQueryClient();

  // API-key status flows through TanStack Query so it inherits the
  // app-wide 60s staleTime + 10min gcTime. First visit hits the backend
  // once; every return visit renders from cache instantly without the
  // old "Not Connected" → "Connected" flash that this page used to
  // show while the fetch was in flight.
  const { data: statusData, isLoading: statusLoading } = useQuery<ApiKeyStatus>({
    queryKey: ["settings-api-key"],
    queryFn: settingsApi.getApiKey,
  });
  const status = statusData ?? null;

  const [draftKey, setDraftKey] = useState<string>("");
  const [reveal, setReveal] = useState<boolean>(false);
  const [saving, setSaving] = useState<boolean>(false);
  const [removing, setRemoving] = useState<boolean>(false);
  const [testing, setTesting] = useState<boolean>(false);
  const [test, setTest] = useState<TestResult | null>(null);
  const [toast, setToast] = useState<string | null>(null);

  const [showLogoutModal, setShowLogoutModal] = useState<boolean>(false);
  const [loggingOut, setLoggingOut] = useState<boolean>(false);

  // Danger Zone — account reset modal state.
  const RESET_PHRASE = "DELETE MY DATA";
  const [showResetModal, setShowResetModal] = useState<boolean>(false);
  const [resetPassword, setResetPassword] = useState<string>("");
  const [resetRevealPwd, setResetRevealPwd] = useState<boolean>(false);
  const [resetPhrase, setResetPhrase] = useState<string>("");
  const [resetSubmitting, setResetSubmitting] = useState<boolean>(false);
  const [resetError, setResetError] = useState<string | null>(null);
  const canSubmitReset =
    !!resetPassword.trim() &&
    resetPhrase.trim() === RESET_PHRASE &&
    !resetSubmitting;

  const closeResetModal = () => {
    if (resetSubmitting) return;
    setShowResetModal(false);
    setResetPassword("");
    setResetPhrase("");
    setResetError(null);
    setResetRevealPwd(false);
  };

  const handleResetAccount = async () => {
    if (!canSubmitReset) return;
    setResetSubmitting(true);
    setResetError(null);
    try {
      await settingsApi.resetAccount(resetPassword, resetPhrase.trim());
      // Blow away every cached query so no stale blueprint/activity/eval
      // data lingers after the reset; the next visit refetches from the
      // now-empty workspace.
      queryClient.clear();
      flash("Your PromptVault workspace has been reset.");
      closeResetModal();
      navigate("/", { replace: true });
    } catch (err: any) {
      const detail = err?.response?.data?.detail;
      let message =
        (typeof detail === "object" && detail?.message) ||
        (typeof detail === "string" && detail) ||
        err?.message ||
        "Reset failed. Try again.";

      // Surface a friendlier message for the throttle. The rate limiter
      // returns a Retry-After header in seconds; show minutes if long.
      if (err?.response?.status === 429) {
        const retryAfter = parseInt(err?.response?.headers?.["retry-after"] || "0", 10);
        if (retryAfter > 60) {
          const mins = Math.ceil(retryAfter / 60);
          message = `Too many reset attempts. Try again in about ${mins} minute${mins === 1 ? "" : "s"}.`;
        } else if (retryAfter > 0) {
          message = `Too many reset attempts. Try again in ${retryAfter} second${retryAfter === 1 ? "" : "s"}.`;
        }
      }

      setResetError(message);
    } finally {
      setResetSubmitting(false);
    }
  };

  const userDisplayName =
    user?.user_metadata?.full_name || user?.email?.split("@")[0] || "PromptVault User";
  const userEmail = user?.email || "user@promptvault.io";
  const userInitials =
    userDisplayName
      .split(" ")
      .map((n: string) => n[0])
      .join("")
      .substring(0, 2)
      .toUpperCase() || "PV";

  const handleLogout = async () => {
    setLoggingOut(true);
    try {
      await signOut();
      navigate("/login", { replace: true });
    } finally {
      setLoggingOut(false);
      setShowLogoutModal(false);
    }
  };

  const [isExtensionConnected, setIsExtensionConnected] = useState<boolean>(() => {
    if (typeof window !== "undefined") {
      return (
        (window as any).__pvExtensionConnected === true ||
        document.documentElement.getAttribute("data-pv-extension-connected") === "true"
      );
    }
    return false;
  });

  useEffect(() => {
    const handleStatus = (e: any) => {
      setIsExtensionConnected(e.detail?.connected ?? false);
    };
    window.addEventListener("pv-extension-status", handleStatus);
    return () => window.removeEventListener("pv-extension-status", handleStatus);
  }, []);

  const flash = (msg: string) => {
    setToast(msg);
    setTimeout(() => setToast(null), 3000);
  };

  // After a save or delete, write the fresh status into the cache
  // directly so the badge updates instantly — no extra round trip.
  const handleSave = async () => {
    const trimmed = draftKey.trim();
    if (!trimmed) {
      flash("Paste your Google Gemini API key first.");
      return;
    }
    setSaving(true);
    setTest(null);
    try {
      const data = await settingsApi.saveApiKey(trimmed);
      queryClient.setQueryData(["settings-api-key"], data);
      setDraftKey("");
      flash("API key saved securely.");
    } catch (err: any) {
      const detail = err?.response?.data?.detail;
      flash(typeof detail === "string" ? detail : detail?.message || "Save failed.");
    } finally {
      setSaving(false);
    }
  };

  const handleRemove = async () => {
    if (!confirm("Remove the stored Gemini API key? Evaluations will stop working until a new key is saved.")) return;
    setRemoving(true);
    setTest(null);
    try {
      const data = await settingsApi.deleteApiKey();
      queryClient.setQueryData(["settings-api-key"], data);
      flash("API key removed.");
    } catch (err: any) {
      const detail = err?.response?.data?.detail;
      flash(typeof detail === "string" ? detail : detail?.message || "Remove failed.");
    } finally {
      setRemoving(false);
    }
  };

  const handleTest = async () => {
    if (draftKey.trim()) {
      await handleSave();
    } else if (!status?.configured) {
      flash("Save an API key before testing.");
      return;
    }
    setTesting(true);
    setTest(null);
    try {
      const res = await settingsApi.testConnection();
      setTest({ success: !!res.connected, message: res.message || "Connected." });
    } catch (err: any) {
      const detail = err?.response?.data?.detail;
      const msg = typeof detail === "object" && detail?.message
        ? detail.message
        : typeof detail === "string"
          ? detail
          : "Connection test failed.";
      setTest({ success: false, message: msg });
    } finally {
      setTesting(false);
    }
  };

  return (
    <motion.div
      initial={{ opacity: 0, y: 15 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.4 }}
      className="space-y-6 max-w-4xl relative"
    >
      <AnimatePresence>
        {toast && (
          <motion.div
            initial={{ opacity: 0, y: -20, scale: 0.95 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: -20, scale: 0.95 }}
            className="fixed top-6 right-6 z-50 bg-neutral-900 border border-neutral-800 text-white px-4 py-2.5 rounded-lg shadow-xl text-xs flex items-center gap-2"
          >
            <Key className="h-4 w-4 text-indigo-400" />
            {toast}
          </motion.div>
        )}
      </AnimatePresence>

      <div>
        <h1 className="text-xl font-bold tracking-tight">Settings</h1>
        <p className="text-xs text-muted-foreground mt-0.5">
          Manage your single AI provider API key, connection status, and account preferences.
        </p>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
        <div className="md:col-span-1 space-y-4">
          <p className="text-xs text-muted-foreground leading-relaxed">
            PromptVault uses <span className="font-semibold text-foreground">Google Gemini</span> for AI Evaluation.
            Configure your key once — it's encrypted, stored on the server under your account, and used automatically
            whenever you run an evaluation.
          </p>
          <div className="p-3 bg-indigo-500/5 border border-indigo-500/10 rounded-xl space-y-2">
            <span className="text-xs font-semibold text-indigo-400 flex items-center gap-1">
              <ShieldCheck className="h-3.5 w-3.5" /> Encrypted at rest
            </span>
            <p className="text-[11px] text-muted-foreground leading-relaxed">
              API keys are encrypted (Fernet) before they hit the database. They're never returned to the browser, logged,
              or stored in localStorage.
            </p>
          </div>
          <a
            href="https://aistudio.google.com/app/apikey"
            target="_blank"
            rel="noreferrer"
            className="flex items-center gap-1.5 text-[11px] text-indigo-400 hover:text-indigo-300"
          >
            <ExternalLink className="h-3 w-3" /> Get a free Gemini API key
          </a>
        </div>

        <div className="md:col-span-2 space-y-6">
          {/* AI Provider */}
          <Card className="glass-card shadow-none">
            <CardHeader className="p-5 border-b border-border/50">
              <div className="flex items-center justify-between gap-2">
                <CardTitle className="text-sm font-semibold flex items-center gap-2">
                  <Sparkles className="h-4 w-4 text-purple-400" />
                  AI Provider
                </CardTitle>
                {statusLoading && !status ? (
                  <Badge variant="outline" className="text-[10px] border-zinc-500/30 text-zinc-400 bg-zinc-500/10 font-medium flex items-center gap-1.5 py-0.5 px-2">
                    <span className="w-1.5 h-1.5 rounded-full bg-zinc-400 animate-pulse" />
                    Checking…
                  </Badge>
                ) : status?.configured ? (
                  <Badge variant="outline" className="text-[10px] border-emerald-500/30 text-emerald-400 bg-emerald-500/10 font-medium flex items-center gap-1.5 py-0.5 px-2">
                    <span className="w-1.5 h-1.5 rounded-full bg-emerald-400 animate-pulse" />
                    Connected
                  </Badge>
                ) : (
                  <Badge variant="outline" className="text-[10px] border-zinc-500/30 text-zinc-400 bg-zinc-500/10 font-medium flex items-center gap-1.5 py-0.5 px-2">
                    <span className="w-1.5 h-1.5 rounded-full bg-zinc-400" />
                    Not Connected
                  </Badge>
                )}
              </div>
              <CardDescription>
                {status?.provider_label || "Google Gemini"} · <span className="font-mono">{status?.model || "gemini"}</span>
              </CardDescription>
            </CardHeader>
            <CardContent className="p-5 space-y-5">
              <div className="space-y-2">
                <div className="flex items-center justify-between">
                  <Label htmlFor="gemini-key" className="flex items-center gap-2">
                    API Key
                    {status?.configured && status?.masked && (
                      <Badge variant="outline" className="text-[9px] py-0 border-emerald-500/30 text-emerald-400 bg-emerald-500/10 font-mono">
                        Saved · {status.masked}
                      </Badge>
                    )}
                  </Label>
                </div>
                <div className="relative">
                  <Input
                    id="gemini-key"
                    type={reveal ? "text" : "password"}
                    placeholder={status?.configured ? "Paste a new key to replace the current one…" : "AIzaSy..."}
                    value={draftKey}
                    onChange={(e) => setDraftKey(e.target.value)}
                    className="pr-10 font-mono text-xs"
                    autoComplete="off"
                    spellCheck={false}
                  />
                  <button
                    type="button"
                    onClick={() => setReveal(v => !v)}
                    className="absolute right-3 top-2.5 text-muted-foreground hover:text-foreground"
                    aria-label={reveal ? "Hide key" : "Show key"}
                  >
                    {reveal ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                  </button>
                </div>
                <p className="text-[10px] text-muted-foreground">
                  The key stays server-side after save. We only ever show you a short masked preview.
                </p>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <Button
                  size="sm"
                  onClick={handleSave}
                  isLoading={saving}
                  disabled={!draftKey.trim() || saving}
                  className="gap-1.5 bg-primary hover:bg-primary/90 text-white"
                >
                  <Save className="h-3.5 w-3.5" />
                  {status?.configured ? "Update Key" : "Save Key"}
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  onClick={handleTest}
                  isLoading={testing}
                  disabled={testing || (!status?.configured && !draftKey.trim())}
                  className="h-8 text-xs gap-1.5 border-indigo-500/30 text-indigo-400 hover:bg-indigo-500/10"
                >
                  <RefreshCw className={`h-3 w-3 ${testing ? "animate-spin" : ""}`} />
                  Test Connection
                </Button>
                {status?.configured && (
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    onClick={handleRemove}
                    isLoading={removing}
                    disabled={removing}
                    className="h-8 text-xs gap-1.5 border-rose-500/30 text-rose-400 hover:bg-rose-500/10 ml-auto"
                  >
                    <Trash2 className="h-3 w-3" />
                    Remove
                  </Button>
                )}
              </div>

              {test && (
                <div
                  className={`text-xs flex items-start gap-2 rounded-lg px-3 py-2 border ${
                    test.success
                      ? "border-emerald-500/30 bg-emerald-500/5 text-emerald-300"
                      : "border-rose-500/30 bg-rose-500/5 text-rose-300"
                  }`}
                >
                  {test.success ? (
                    <CheckCircle2 className="h-3.5 w-3.5 shrink-0 mt-0.5" />
                  ) : (
                    <AlertCircle className="h-3.5 w-3.5 shrink-0 mt-0.5" />
                  )}
                  <span className="leading-relaxed">{test.message}</span>
                </div>
              )}
            </CardContent>
          </Card>

          {/* Account */}
          <Card className="glass-card shadow-none">
            <CardHeader className="p-5 border-b border-border/50">
              <CardTitle className="text-sm font-semibold flex items-center gap-2">
                <UserCheck className="h-4 w-4 text-indigo-400" />
                Account
              </CardTitle>
              <CardDescription>
                Signed in via Supabase. Log out to clear this browser's session.
              </CardDescription>
            </CardHeader>
            <CardContent className="p-5 flex items-center justify-between gap-4">
              <div className="flex items-center gap-3 min-w-0">
                <div className="h-10 w-10 rounded-full bg-gradient-to-tr from-indigo-600 to-purple-600 border border-indigo-400/40 flex items-center justify-center text-white text-xs font-bold shrink-0 shadow-sm">
                  {userInitials}
                </div>
                <div className="min-w-0">
                  <div className="text-xs font-bold text-foreground truncate">{userDisplayName}</div>
                  <div className="text-[11px] text-muted-foreground font-mono truncate">{userEmail}</div>
                </div>
              </div>
              <Button
                size="sm"
                variant="outline"
                onClick={() => setShowLogoutModal(true)}
                isLoading={loggingOut}
                disabled={loggingOut}
                className="h-8 text-xs gap-1.5 border-rose-500/30 text-rose-400 hover:bg-rose-500/10 shrink-0"
              >
                <LogOut className="h-3.5 w-3.5" />
                Log out
              </Button>
            </CardContent>
          </Card>

          {/* Browser extension (preserved) */}
          <Card className="glass-card shadow-none">
            <CardHeader className="p-5 border-b border-border/50">
              <div className="flex items-center justify-between">
                <CardTitle className="text-sm font-semibold flex items-center gap-2">
                  <video
                    src="/pv-logo-loop.mp4"
                    autoPlay
                    loop
                    muted
                    playsInline
                    className="w-4 h-4 object-contain"
                  />
                  Browser Extension
                </CardTitle>
                {isExtensionConnected ? (
                  <Badge variant="outline" className="text-[10px] border-emerald-500/30 text-emerald-400 bg-emerald-500/10 font-medium flex items-center gap-1.5 py-0.5 px-2">
                    <span className="w-1.5 h-1.5 rounded-full bg-emerald-400 animate-pulse" />
                    Connected
                  </Badge>
                ) : (
                  <Badge variant="outline" className="text-[10px] border-zinc-500/30 text-zinc-400 bg-zinc-500/10 font-medium flex items-center gap-1.5 py-0.5 px-2">
                    <span className="w-1.5 h-1.5 rounded-full bg-zinc-400" />
                    Not Connected
                  </Badge>
                )}
              </div>
              <CardDescription>
                {isExtensionConnected
                  ? "PromptVault Extension is ready."
                  : "Save prompts directly from ChatGPT, Claude, Gemini and more."}
              </CardDescription>
            </CardHeader>
            <CardContent className="p-5 flex items-center justify-between gap-4">
              <p className="text-xs text-muted-foreground leading-relaxed">
                {isExtensionConnected
                  ? "Your authenticated session is active and synced with the Chrome Extension."
                  : "Install the extension to capture prompts from AI web applications in one click."}
              </p>
              <Button
                size="sm"
                onClick={() => window.open(PROMPTVAULT_EXTENSION_STORE_URL, "_blank")}
                className="bg-purple-600 hover:bg-purple-500 text-white text-xs font-semibold shrink-0 cursor-pointer"
              >
                {isExtensionConnected ? "Manage Extension" : "Install Extension"}
              </Button>
            </CardContent>
          </Card>
        </div>
      </div>

      {/* Danger Zone — absolute bottom of the Settings page. Separated
          from the normal sections above by a wide margin and red-tinted
          card chrome so it reads as destructive at a glance. */}
      <div className="mt-10 pt-6 border-t border-red-500/15">
        <Card className="glass-card shadow-none border-red-500/30 bg-red-500/[0.04]">
          <CardHeader className="p-5 border-b border-red-500/20">
            <div className="flex items-center gap-2">
              <AlertTriangle className="h-4 w-4 text-red-400" />
              <CardTitle className="text-sm font-semibold text-red-300">
                Danger Zone
              </CardTitle>
            </div>
            <CardDescription className="text-xs text-red-300/70 mt-1">
              Irreversible actions. Please read carefully.
            </CardDescription>
          </CardHeader>
          <CardContent className="p-5">
            <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
              <div className="min-w-0 pr-0 sm:pr-6">
                <h4 className="text-sm font-semibold text-foreground">
                  Reset My PromptVault Account
                </h4>
                <p className="text-xs text-muted-foreground mt-1 leading-relaxed">
                  Permanently delete all your saved prompts, blueprints,
                  versions, comparison history, and AI evaluation data.
                  Your login stays — so you can start fresh.
                </p>
              </div>
              <Button
                variant="danger"
                onClick={() => setShowResetModal(true)}
                className="!bg-red-600 hover:!bg-red-500 !text-white !border-red-600 hover:!border-red-500 text-xs font-semibold shrink-0 gap-2 shadow-md shadow-red-500/20"
              >
                <Trash2 className="h-3.5 w-3.5" />
                Reset My Account
              </Button>
            </div>
          </CardContent>
        </Card>
      </div>

      <LogoutModal
        isOpen={showLogoutModal}
        onClose={() => setShowLogoutModal(false)}
        onConfirm={handleLogout}
        isLoading={loggingOut}
      />

      {/* Account reset confirmation modal */}
      <AnimatePresence>
        {showResetModal && (
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            className="fixed inset-0 z-[60] flex items-center justify-center p-4"
          >
            <div
              className="absolute inset-0 bg-black/70 backdrop-blur-sm"
              onClick={closeResetModal}
            />
            <motion.div
              initial={{ opacity: 0, scale: 0.96, y: 8 }}
              animate={{ opacity: 1, scale: 1, y: 0 }}
              exit={{ opacity: 0, scale: 0.96, y: 8 }}
              transition={{ duration: 0.15 }}
              className="relative w-full max-w-md rounded-2xl border border-red-500/30 bg-neutral-950/95 shadow-2xl shadow-red-500/10"
            >
              <div className="flex items-start justify-between p-5 border-b border-red-500/15">
                <div className="flex items-center gap-2.5">
                  <div className="h-8 w-8 rounded-lg bg-red-500/15 text-red-400 flex items-center justify-center">
                    <AlertTriangle className="h-4 w-4" />
                  </div>
                  <div>
                    <h3 className="text-sm font-semibold text-foreground">
                      Reset My PromptVault Account
                    </h3>
                    <p className="text-[11px] text-muted-foreground mt-0.5">
                      This action cannot be undone.
                    </p>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={closeResetModal}
                  disabled={resetSubmitting}
                  className="text-muted-foreground hover:text-foreground transition-colors disabled:opacity-40"
                  aria-label="Close"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>

              <div className="p-5 space-y-4">
                <div className="rounded-lg border border-red-500/25 bg-red-500/[0.06] p-3 text-[11px] text-red-200/90 leading-relaxed">
                  You are about to permanently delete every blueprint,
                  version, test case, comparison, and AI evaluation on
                  this account. Your login credentials will remain so
                  you can sign back in to a fresh workspace.
                </div>

                <div className="space-y-2">
                  <Label htmlFor="reset-pwd">
                    Your PromptVault account password
                  </Label>
                  <div className="relative">
                    <Input
                      id="reset-pwd"
                      type={resetRevealPwd ? "text" : "password"}
                      value={resetPassword}
                      onChange={(e) => {
                        setResetPassword(e.target.value);
                        if (resetError) setResetError(null);
                      }}
                      placeholder="Current password"
                      className="pr-10"
                      autoComplete="current-password"
                      autoFocus
                      disabled={resetSubmitting}
                    />
                    <button
                      type="button"
                      onClick={() => setResetRevealPwd((v) => !v)}
                      className="absolute right-3 top-2.5 text-muted-foreground hover:text-foreground"
                      aria-label={resetRevealPwd ? "Hide password" : "Show password"}
                    >
                      {resetRevealPwd ? (
                        <EyeOff className="h-4 w-4" />
                      ) : (
                        <Eye className="h-4 w-4" />
                      )}
                    </button>
                  </div>
                </div>

                <div className="space-y-2">
                  <Label htmlFor="reset-phrase">
                    Type{" "}
                    <code className="px-1.5 py-0.5 rounded bg-red-500/15 text-red-300 font-mono text-[10px]">
                      {RESET_PHRASE}
                    </code>{" "}
                    to confirm
                  </Label>
                  <Input
                    id="reset-phrase"
                    type="text"
                    value={resetPhrase}
                    onChange={(e) => {
                      setResetPhrase(e.target.value);
                      if (resetError) setResetError(null);
                    }}
                    placeholder={RESET_PHRASE}
                    autoComplete="off"
                    spellCheck={false}
                    disabled={resetSubmitting}
                    className="font-mono text-xs"
                  />
                </div>

                {resetError && (
                  <div className="flex items-start gap-2 text-[11px] text-red-300 bg-red-500/10 border border-red-500/25 rounded-lg p-2.5">
                    <AlertCircle className="h-3.5 w-3.5 shrink-0 mt-0.5" />
                    <span>{resetError}</span>
                  </div>
                )}
              </div>

              <div className="flex items-center justify-end gap-2 p-5 pt-0">
                <Button
                  variant="outline"
                  onClick={closeResetModal}
                  disabled={resetSubmitting}
                  className="text-xs"
                >
                  Cancel
                </Button>
                <Button
                  variant="danger"
                  onClick={handleResetAccount}
                  disabled={!canSubmitReset}
                  isLoading={resetSubmitting}
                  className="!bg-red-600 hover:!bg-red-500 !text-white !border-red-600 hover:!border-red-500 text-xs font-semibold gap-2 shadow-md shadow-red-500/20 disabled:opacity-40 disabled:cursor-not-allowed"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                  Permanently Reset Account
                </Button>
              </div>
            </motion.div>
          </motion.div>
        )}
      </AnimatePresence>
    </motion.div>
  );
};
