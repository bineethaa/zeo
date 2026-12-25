import React, { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useAuth, roleHome } from "../lib/auth";
import "./zeo/connected.css";

import { toast } from "sonner";
import { apiErrorMessage } from "../lib/api";

export default function Login() {
  const { login } = useAuth();
  const nav = useNavigate();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [loading, setLoading] = useState(false);

  const onSubmit = async (e) => {
    e.preventDefault();
    setLoading(true);
    try {
      const u = await login(email, password);
      toast.success(`Welcome back, ${u.name}!`);
      nav(u.must_change_password ? "/my-profile" : roleHome(u.role));
    } catch (err) {
      toast.error(apiErrorMessage(err, "Login failed"));
    } finally {
      setLoading(false);
    }
  };

  return <main className="zeo-signin">
    <section className="zc-welcome"><Link to="/" className="zc-logo"><img src="/zeo-approved-signature.svg" alt="Zeo"/></Link><div><p className="zc-eyebrow">A CLOSER CIRCLE</p><h1>Every person.<br/>One shared<br/><em>purpose.</em></h1><p>A thoughtful space for the people<br/>who support a child's world.</p></div><span>Home. School. Care. Together.</span></section>
    <section className="zc-signin-panel"><div className="zc-signin-form"><p className="zc-eyebrow">WELCOME TO ZEO</p><h2 data-testid="login-title">Good to have you here.</h2><p>Sign in to your workspace.</p><form onSubmit={onSubmit} data-testid="login-form"><label htmlFor="zeo-email">Email address</label><input id="zeo-email" type="email" autoComplete="username" required value={email} onChange={e=>setEmail(e.target.value)} data-testid="login-email" placeholder="you@example.com"/><div className="zc-password-label"><label htmlFor="zeo-password">Password</label><Link to="/forgot-password" data-testid="login-forgot-password-link">Forgot password?</Link></div><input id="zeo-password" type="password" autoComplete="current-password" required value={password} onChange={e=>setPassword(e.target.value)} data-testid="login-password"/><button type="submit" disabled={loading} data-testid="login-submit">{loading?'Signing in…':'Sign in to Zeo'} <span aria-hidden="true">→</span></button></form><p className="zc-signin-note">Your account determines your workspace and access.</p>{['127.0.0.1','localhost'].includes(window.location.hostname)&&<details className="zc-local-accounts"><summary>Local test accounts</summary><p>Use synthetic records only. Password: <code>ZeoLocalReview!2026</code></p><ul>{['parent@example.com','child@example.com','therapist@example.com','special_educator@example.com','teacher@example.com','caregiver@example.com','school_admin@example.com','patient1@example.com','doctor1@example.com','receptionist1@example.com','clinicadmin1@example.com','superadmin1@example.com'].map(account=><li key={account}><button type="button" onClick={()=>{setEmail(account);setPassword('ZeoLocalReview!2026')}}>{account}</button></li>)}</ul></details>}</div></section>
  </main>;
}
