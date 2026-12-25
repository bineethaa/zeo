import React, { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ResponsiveContainer, LineChart, Line, CartesianGrid, XAxis, YAxis, Tooltip, Legend } from "recharts";
import { Activity, Building2, CalendarDays, Clock, IndianRupee, Sparkles, UserRound, Users } from "lucide-react";
import { DashboardLayout } from "../../components/DashboardLayout";
import api, { apiErrorMessage } from "../../lib/api";

const metricOptions=[
  ["platform_revenue","Platform revenue"],["clinics","New clinics"],["patients","New patient records"],
  ["users","New users"],["receptionists","New receptionists"],["ai_usage","AI token usage"],["appointments","Appointments created"],
];
const icons={platform_revenue:IndianRupee,clinics:Building2,patients:UserRound,users:Users,receptionists:Users,ai_usage:Sparkles,appointments:CalendarDays};
const format=(key,item)=>key==="platform_revenue"?new Intl.NumberFormat("en-IN",{style:"currency",currency:"INR",maximumFractionDigits:0}).format((item?.value_minor||0)/100):Number(item?.value||0).toLocaleString("en-IN");
const chartValue=(value,unit)=>unit==="minor_currency"?value/100:value;

export default function SuperAdminDashboardV2({links}) {
  const [summary,setSummary]=useState(null),[trend,setTrend]=useState(null),[metric,setMetric]=useState("platform_revenue"),[period,setPeriod]=useState("30d");
  const [loading,setLoading]=useState(true),[trendLoading,setTrendLoading]=useState(true),[error,setError]=useState("");
  const loadSummary=useCallback(async()=>{setLoading(true);setError("");try{setSummary((await api.get("/admin/dashboard-v2")).data);}catch(e){setError(apiErrorMessage(e,"Dashboard could not be loaded."));}finally{setLoading(false);}},[]);
  const loadTrend=useCallback(async()=>{setTrendLoading(true);setError("");try{setTrend((await api.get(`/admin/dashboard-trend?metric=${metric}&period=${period}`)).data);}catch(e){setError(apiErrorMessage(e,"Trend could not be loaded."));}finally{setTrendLoading(false);}},[metric,period]);
  useEffect(()=>{loadSummary();},[loadSummary]); useEffect(()=>{loadTrend();},[loadTrend]);
  const retry=()=>{loadSummary();loadTrend();};
  const data=(trend?.points||[]).map(p=>({...p,value:chartValue(p.value,trend.unit),previous_value:chartValue(p.previous_value,trend.unit)}));
  return <DashboardLayout links={links} title="Platform Overview">
    <div className="mb-4 flex flex-wrap items-center justify-between gap-2"><p className="text-sm text-slate-600">Authoritative platform aggregates · UTC · No patient-identifying data</p>{summary?.as_of&&<time className="text-xs text-slate-500" dateTime={summary.as_of}>Updated {new Date(summary.as_of).toLocaleString()}</time>}</div>
    {error&&<div role="alert" className="mb-4 rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-800">{error}<button onClick={retry} className="ml-3 font-bold underline">Retry</button></div>}
    {loading?<DashboardSkeleton/>:<div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-3" aria-label="Platform metrics">
      {metricOptions.map(([key,label])=>{const Icon=icons[key];const item=summary?.metrics?.[key];return <div className="mg-card p-4" key={key} data-testid={`metric-${key}`}><div className="flex items-start justify-between"><div><div className="text-xs font-bold uppercase tracking-wide text-slate-500">{label}</div><div className="mt-2 text-2xl font-extrabold text-mg-navy">{format(key,item)}</div></div><Icon aria-hidden="true" className="w-5 h-5 text-mg-medical"/></div><p className="mt-2 text-xs text-slate-500">{item?.definition}</p></div>})}
    </div>}
    <div className="grid xl:grid-cols-3 gap-5 mt-5">
      <section className="mg-card p-5 xl:col-span-2" aria-labelledby="trend-title"><div className="flex flex-wrap items-end justify-between gap-3"><div><h2 id="trend-title" className="font-bold text-mg-navy">Platform trend</h2><p className="text-xs text-slate-500">Current period compared with the immediately preceding equal period.</p></div><div className="flex flex-wrap gap-2"><label className="text-xs font-semibold">Metric<select className="mg-input mt-1" value={metric} onChange={e=>setMetric(e.target.value)}>{metricOptions.map(([v,l])=><option value={v} key={v}>{l}</option>)}</select></label><label className="text-xs font-semibold">Period<select className="mg-input mt-1" value={period} onChange={e=>setPeriod(e.target.value)}>{[["7d","7 days"],["30d","30 days"],["90d","90 days"],["12m","12 months"]].map(([v,l])=><option value={v} key={v}>{l}</option>)}</select></label></div></div>
        {trendLoading?<div className="h-72 animate-pulse bg-slate-100 rounded mt-4" aria-label="Loading trend"/>:data.length?<><div className="mt-3 text-sm"><strong>{trend.change_percent==null?"No prior-period baseline":`${trend.change_percent>=0?"+":""}${trend.change_percent}%`}</strong><span className="text-slate-500"> versus previous period</span></div><div className="h-72 mt-2"><ResponsiveContainer width="100%" height="100%"><LineChart data={data}><CartesianGrid stroke="#e2e8f0"/><XAxis dataKey="label" fontSize={11}/><YAxis fontSize={11}/><Tooltip/><Legend/><Line name="Current" dataKey="value" stroke="#0EA5A4" strokeWidth={2} dot={false}/><Line name="Previous period" dataKey="previous_value" stroke="#94a3b8" strokeDasharray="5 5" dot={false}/></LineChart></ResponsiveContainer></div></>:<div className="h-72 flex items-center justify-center text-sm text-slate-500">No activity in this period.</div>}
      </section>
      <section className="mg-card p-5" aria-labelledby="risk-title"><h2 id="risk-title" className="font-bold text-mg-navy flex items-center gap-2"><Activity className="w-4 h-4"/>Renewals & risk</h2><p className="text-xs text-slate-500 mt-1">Compact subscription attention queue.</p><div className="mt-4 space-y-3">{[["renewals_30d","Renewals in 30 days"],["overdue","Overdue subscriptions"],["trials_ending_7d","Trials ending in 7 days"],["suspended_clinics","Suspended clinics"]].map(([k,l])=><div className="flex justify-between border-b pb-2" key={k}><span className="text-sm">{l}</span><strong className={k==="overdue"?"text-red-700":"text-mg-navy"}>{summary?.risk?.[k]||0}</strong></div>)}</div><Link to="/super-admin/reports" className="mg-btn-secondary mt-5 inline-flex w-full justify-center">Open detailed reports</Link></section>
    </div>
  </DashboardLayout>;
}
function DashboardSkeleton(){return <div className="grid grid-cols-2 xl:grid-cols-4 gap-3" aria-label="Loading dashboard">{Array.from({length:7}).map((_,i)=><div key={i} className="h-28 rounded-xl bg-slate-100 animate-pulse"/>)}</div>}
