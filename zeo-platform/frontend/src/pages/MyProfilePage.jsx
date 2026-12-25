import React,{useCallback,useEffect,useState} from "react";
import {toast} from "sonner";
import {Home} from "lucide-react";
import api from "../lib/api";
import {DashboardLayout} from "../components/DashboardLayout";
import {useAuth,roleHome} from "../lib/auth";

export default function MyProfilePage(){
 const {user,checkAuth,logout}=useAuth();
 const [form,setForm]=useState(null),[password,setPassword]=useState({current_password:"",new_password:""}),[email,setEmail]=useState({new_email:"",current_password:"",code:""}),[sent,setSent]=useState(false),[loadError,setLoadError]=useState(""),[loading,setLoading]=useState(true),[pending,setPending]=useState("");
 const load=useCallback(async()=>{setLoading(true);setLoadError("");try{setForm((await api.get("/profile")).data)}catch(e){setLoadError(e?.response?.data?.detail||"Could not load your profile.")}finally{setLoading(false)}},[]);
 useEffect(()=>{load()},[load]);
 const run=async(key,fn)=>{if(pending)return;setPending(key);try{await fn()}finally{setPending("")}};
 const save=e=>{e.preventDefault();run("save",async()=>{try{await api.patch("/profile",{name:form.name,phone:form.phone||null,picture:form.picture||null});await checkAuth();toast.success("Profile updated")}catch(err){toast.error(err?.response?.data?.detail||"Profile could not be updated")}})};
 const changePassword=e=>{e.preventDefault();run("password",async()=>{try{await api.post("/profile/change-password",password);toast.success("Password changed. Please sign in again.");await logout()}catch(err){toast.error(err?.response?.data?.detail||"Password could not be changed")}})};
 const requestEmail=()=>run("email-request",async()=>{try{await api.post("/profile/email/request",{new_email:email.new_email,current_password:email.current_password});setSent(true);toast.success("Verification code sent")}catch(err){toast.error(err?.response?.data?.detail||"Could not send code")}});
 const confirmEmail=()=>run("email-confirm",async()=>{try{await api.post("/profile/email/confirm",{new_email:email.new_email,code:email.code});toast.success("Email changed. Please sign in again.");await logout()}catch(err){toast.error(err?.response?.data?.detail||"Could not verify code")}});
 const nav=user?.must_change_password?[]:[{to:roleHome(user?.role),label:"Home",icon:<Home className="w-4 h-4"/>}];
 if(loadError)return <DashboardLayout links={nav} title="My Profile"><div className="mg-card" role="alert"><p>{loadError}</p><button type="button" onClick={load} className="mg-btn-primary mt-3">Retry</button></div></DashboardLayout>;
 if(loading||!form)return <DashboardLayout links={nav} title="My Profile"><div className="mg-card" role="status">Loading profile…</div></DashboardLayout>;
 return <DashboardLayout links={nav} title="My Profile"><div className="grid lg:grid-cols-2 gap-6 max-w-5xl">
  <form onSubmit={save} className="mg-card space-y-4"><h2 className="font-bold text-mg-navy">Personal details</h2>
   <Label text="Name"><input required className="mg-input mt-1" value={form.name||""} onChange={e=>setForm({...form,name:e.target.value})}/></Label>
   <Label text="Phone"><input type="tel" className="mg-input mt-1" value={form.phone||""} onChange={e=>setForm({...form,phone:e.target.value})}/></Label>
   <Label text="Login email"><input type="email" className="mg-input mt-1 bg-slate-50" value={form.email||""} disabled/></Label>
   <p className="text-xs text-slate-500">Roles, permissions, branch assignments and employment details are managed by your administrator.</p><button disabled={!!pending} className="mg-btn-primary">{pending==="save"?"Saving…":"Save profile"}</button>
  </form>
  <div className="space-y-6"><form onSubmit={changePassword} className="mg-card space-y-3"><h2 className="font-bold text-mg-navy">Change password</h2>
   <Label text="Current password"><input required autoComplete="current-password" type="password" className="mg-input mt-1" value={password.current_password} onChange={e=>setPassword({...password,current_password:e.target.value})}/></Label>
   <Label text="New password"><input required minLength={12} autoComplete="new-password" type="password" className="mg-input mt-1" value={password.new_password} onChange={e=>setPassword({...password,new_password:e.target.value})}/></Label>
   <p className="text-xs text-slate-500">Use 12+ characters with uppercase, lowercase, a number and a symbol.</p><button disabled={!!pending} className="mg-btn-primary">{pending==="password"?"Changing…":"Change password"}</button>
  </form>
  <div className="mg-card space-y-3"><h2 className="font-bold text-mg-navy">Change login email</h2>
   <Label text="New email"><input required type="email" className="mg-input mt-1" value={email.new_email} onChange={e=>setEmail({...email,new_email:e.target.value})}/></Label>
   {!sent?<><Label text="Current password"><input required autoComplete="current-password" type="password" className="mg-input mt-1" value={email.current_password} onChange={e=>setEmail({...email,current_password:e.target.value})}/></Label><button type="button" disabled={!!pending||!email.new_email||!email.current_password} onClick={requestEmail} className="mg-btn-secondary">{pending==="email-request"?"Sending…":"Send verification code"}</button></>:<><Label text="Verification code"><input required className="mg-input mt-1" inputMode="numeric" pattern="[0-9]{6}" maxLength={6} value={email.code} onChange={e=>setEmail({...email,code:e.target.value})}/></Label><button type="button" disabled={!!pending||email.code.length!==6} onClick={confirmEmail} className="mg-btn-primary">{pending==="email-confirm"?"Verifying…":"Verify and change email"}</button></>}
  </div></div>
 </div></DashboardLayout>;
}
function Label({text,children}){return <label className="block text-sm">{text}{children}</label>}
