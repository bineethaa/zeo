import React, { useEffect, useRef } from "react";
import { useNavigate } from "react-router-dom";
import api from "../lib/api";
import { useAuth, roleHome } from "../lib/auth";
import { Mascot } from "../components/Mascot";
import { beginStaffActivity } from "../lib/staffIdle";

export default function AuthCallback() {
  const nav = useNavigate();
  const { checkAuth } = useAuth();
  const processed = useRef(false);

  useEffect(() => {
    if (processed.current) return;
    processed.current = true;
    const hash = window.location.hash;
    const m = hash.match(/session_id=([^&]+)/);
    if (!m) {
      nav("/login");
      return;
    }
    const session_id = m[1];
    (async () => {
      try {
        const r = await api.post("/auth/google/session", { session_id });
        const user = r.data.user;
        // Backend already set httpOnly cookie. Also store token via Bearer as fallback.
        if (r.data.session_token) sessionStorage.setItem("mg_token", r.data.session_token);
        beginStaffActivity(user);
        await checkAuth();
        nav(roleHome(user.role));
      } catch (e) {
        nav("/login");
      }
    })();
  }, [nav, checkAuth]);

  return (
    <div className="min-h-screen flex items-center justify-center mg-gradient-soft">
      <div className="text-center">
        <Mascot size={96} className="mx-auto mg-float" />
        <div className="mt-4 text-mg-navy font-bold">Welcoming you back…</div>
      </div>
    </div>
  );
}
