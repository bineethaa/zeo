import React, { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { toast } from "sonner";
import api, { apiErrorMessage } from "../lib/api";
import { MediGenieLogo } from "../components/MediGenieLogo";

function Shell({ title, subtitle, children }) {
  return <div className="min-h-screen bg-slate-50 flex items-center justify-center p-6"><div className="mg-card w-full max-w-md">
    <Link to="/" className="flex justify-center mb-6"><MediGenieLogo size={56} /></Link>
    <h1 className="text-2xl font-extrabold text-mg-navy">{title}</h1><p className="text-sm text-slate-500 mt-1">{subtitle}</p>{children}
  </div></div>;
}

export function ForgotPassword() {
  const [email, setEmail] = useState(""); const [busy, setBusy] = useState(false); const [sent, setSent] = useState(false);
  const submit = async (event) => { event.preventDefault(); setBusy(true); try {
    await api.post("/auth/forgot-password", { email }); setSent(true);
  } catch (error) { toast.error(apiErrorMessage(error, "Password-reset request could not be submitted")); } finally { setBusy(false); } };
  return <Shell title="Forgot password" subtitle="Enter the email address used for your MediGenie account.">
    {sent ? <div className="mt-6"><div className="rounded-xl border border-green-200 bg-green-50 p-4 text-sm text-green-800">If an active account exists for that email, a reset link has been sent. Check your inbox and spam folder.</div><Link className="mg-btn-secondary mt-5 w-full justify-center" to="/login">Back to sign in</Link></div> :
    <form onSubmit={submit} className="mt-6 space-y-4"><label className="text-sm font-medium text-slate-700 block">Email<input autoFocus required type="email" className="mg-input mt-1.5" value={email} onChange={(event) => setEmail(event.target.value)} data-testid="forgot-email" /></label><button disabled={busy} className="mg-btn-primary w-full justify-center" data-testid="forgot-submit">{busy ? "Sending…" : "Send reset link"}</button><Link className="block text-center text-sm font-semibold text-mg-medical" to="/login">Back to sign in</Link></form>}
  </Shell>;
}

export function ResetPassword() {
  const [params] = useSearchParams(); const token = params.get("token") || "";
  const [password, setPassword] = useState(""); const [confirm, setConfirm] = useState(""); const [busy, setBusy] = useState(false); const [done, setDone] = useState(false);
  const submit = async (event) => { event.preventDefault(); if (password !== confirm) return toast.error("Passwords do not match"); setBusy(true); try {
    await api.post("/auth/reset-password", { token, new_password: password }); setDone(true);
  } catch (error) { toast.error(apiErrorMessage(error, "Password could not be reset")); } finally { setBusy(false); } };
  return <Shell title="Create a new password" subtitle="Use at least 12 characters and keep it unique to MediGenie.">
    {!token ? <div className="mt-6"><div className="rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-700">This reset link is incomplete. Request a new link.</div><Link className="mg-btn-secondary mt-5 w-full justify-center" to="/forgot-password">Request reset link</Link></div> : done ?
    <div className="mt-6"><div className="rounded-xl border border-green-200 bg-green-50 p-4 text-sm text-green-800">Your password has been reset successfully.</div><Link className="mg-btn-primary mt-5 w-full justify-center" to="/login">Sign in</Link></div> :
    <form onSubmit={submit} className="mt-6 space-y-4"><label className="text-sm font-medium text-slate-700 block">New password<input required minLength={12} type="password" className="mg-input mt-1.5" value={password} onChange={(event) => setPassword(event.target.value)} data-testid="reset-password" /></label><label className="text-sm font-medium text-slate-700 block">Confirm new password<input required minLength={12} type="password" className="mg-input mt-1.5" value={confirm} onChange={(event) => setConfirm(event.target.value)} data-testid="reset-confirm" /></label><button disabled={busy} className="mg-btn-primary w-full justify-center" data-testid="reset-submit">{busy ? "Resetting…" : "Reset password"}</button></form>}
  </Shell>;
}
