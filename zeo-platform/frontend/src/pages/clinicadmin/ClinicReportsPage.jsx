import React, { useCallback, useEffect, useState } from "react";
import { Download, RefreshCw } from "lucide-react";
import { Area, AreaChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import api from "../../lib/api";
import { DashboardLayout } from "../../components/DashboardLayout";
import { StatCard } from "../../components/Common";
import { toast } from "sonner";

const iso = (date) => date.toISOString().slice(0, 10);
const initialStart = () => { const date = new Date(); date.setDate(date.getDate() - 29); return iso(date); };
const formatMoney = (value, currency) => currency === "MIXED"
  ? `${value ?? 0} minor units`
  : new Intl.NumberFormat(undefined, { style: "currency", currency: currency || "INR" }).format(value || 0);
const ZERO_DECIMAL = new Set(["BIF","CLP","DJF","GNF","ISK","JPY","KMF","KRW","PYG","RWF","UGX","VND","VUV","XAF","XOF","XPF"]);
const formatMinorMoney = (value, currency) => currency === "MIXED" ? `${value ?? 0} minor units` : formatMoney((value || 0) / (ZERO_DECIMAL.has(currency) ? 1 : 100), currency);
const changeText = (value) => value == null ? "No previous-period baseline" : `${value > 0 ? "+" : ""}${value}% vs previous period`;

export default function ClinicReportsPage({ links }) {
  const [filters, setFilters] = useState({ start: initialStart(), end: iso(new Date()), branch_id: "" });
  const [branches, setBranches] = useState([]);
  const [branchesLoading, setBranchesLoading] = useState(true);
  const [branchError, setBranchError] = useState("");
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [exporting, setExporting] = useState(false);

  const loadBranches = useCallback(async () => {
    setBranchesLoading(true); setBranchError("");
    try { setBranches((await api.get("/organization/context")).data?.branches || []); }
    catch (e) { setBranchError(e?.response?.data?.detail || "Branch choices could not be loaded."); }
    finally { setBranchesLoading(false); }
  }, []);
  const load = useCallback(async () => {
    setLoading(true); setError("");
    try {
      const params = { start: filters.start, end: filters.end, ...(filters.branch_id && { branch_id: filters.branch_id }) };
      setData((await api.get("/clinic/reports", { params })).data);
    } catch (e) { setError(e?.response?.data?.detail || "The report could not be loaded."); }
    finally { setLoading(false); }
  }, [filters]);
  useEffect(() => { loadBranches(); }, [loadBranches]);
  useEffect(() => { load(); }, [load]);

  const exportCsv = async () => {
    setExporting(true);
    try {
      const params = { start: filters.start, end: filters.end, ...(filters.branch_id && { branch_id: filters.branch_id }) };
      const response = await api.get("/clinic/reports/export.csv", { params, responseType: "blob" });
      const url = URL.createObjectURL(response.data); const anchor = document.createElement("a");
      anchor.href = url; anchor.download = `clinic-report-${filters.start}-${filters.end}.csv`;
      anchor.style.display = "none"; document.body.appendChild(anchor); anchor.click(); anchor.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      toast.success("Report exported");
    } catch { toast.error("Export failed"); }
    finally { setExporting(false); }
  };

  const currency = data?.meta?.currency || "INR";
  const kpis = data?.kpis || {};
  const dimensions = ["doctor", "service", "category", "branch", "payment_method"];
  const chainCompletion = kpis.treatment_chains_started ? Math.round(kpis.treatment_chains_completed * 1000 / kpis.treatment_chains_started) / 10 : 0;

  return <DashboardLayout links={links} title="Reports"><section aria-labelledby="report-heading" aria-busy={loading}>
    <div className="mb-5 flex flex-wrap items-end justify-between gap-4">
      <div><h2 id="report-heading" className="text-xl font-bold text-mg-navy">Clinic performance</h2><p className="text-sm text-slate-500">Revenue, collections and operational activity use your branch timezone.</p></div>
      <div className="flex flex-wrap items-end gap-2">
        <label className="text-xs text-slate-600">Branch<select aria-label="Report branch" className="mg-input mt-1 block" value={filters.branch_id} disabled={branchesLoading || !!branchError} onChange={(e) => setFilters({ ...filters, branch_id: e.target.value })}><option value="">Current branch</option>{branches.length > 1 && <option value="all">All branches</option>}{branches.map((branch) => <option key={branch.clinic_id} value={branch.clinic_id}>{branch.name}</option>)}</select></label>
        <label className="text-xs text-slate-600">From<input aria-label="Report start date" className="mg-input mt-1 block" type="date" value={filters.start} max={filters.end} onChange={(e) => setFilters({ ...filters, start: e.target.value })}/></label>
        <label className="text-xs text-slate-600">To<input aria-label="Report end date" className="mg-input mt-1 block" type="date" value={filters.end} min={filters.start} onChange={(e) => setFilters({ ...filters, end: e.target.value })}/></label>
        <button type="button" className="mg-btn-secondary" onClick={load} disabled={loading}><RefreshCw aria-hidden="true" className={`h-4 w-4 ${loading ? "animate-spin" : ""}`}/> Refresh</button>
        <button type="button" className="mg-btn-primary" onClick={exportCsv} disabled={exporting || loading || !data}><Download aria-hidden="true" className="h-4 w-4"/> {exporting ? "Exporting…" : "Export CSV"}</button>
      </div>
    </div>
    {branchError && <div role="alert" className="mg-card mb-4 border-amber-200 bg-amber-50 text-sm text-amber-800">{branchError}<button type="button" className="ml-3 underline" onClick={loadBranches}>Retry branches</button></div>}
    {error && <div role="alert" className="mg-card mb-4 border-red-200 bg-red-50 text-sm text-red-700">{error}<button type="button" className="ml-3 underline" onClick={load}>Retry</button></div>}
    {loading && !data && <div role="status" className="mg-card text-sm text-slate-500">Loading clinic report…</div>}
    {loading && data && <p role="status" className="mb-3 text-sm text-slate-500">Updating report…</p>}
    {data && <>
      <p className="mb-3 text-xs text-slate-500">{data.meta.start} to {data.meta.end} · {data.meta.timezone} · {currency}</p>
      <div className="mb-6 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-5"><StatCard label="Invoiced" value={formatMoney(data.financial.invoiced,currency)}/><StatCard label="Gross collected" value={formatMoney(data.financial.gross_collected,currency)}/><StatCard label="Refunded" value={formatMoney(data.financial.refunded,currency)}/><StatCard label="Net collected" value={formatMoney(data.financial.net_collected,currency)}/><StatCard label="Outstanding" value={formatMoney(data.financial.outstanding,currency)}/></div>
      <section className="mg-card mb-6" aria-labelledby="comparison-heading"><h3 id="comparison-heading" className="font-bold text-mg-navy">Previous period comparison</h3><p className="mb-4 text-xs text-slate-500">{data.comparison.start} to {data.comparison.end}</p><div className="grid gap-4 sm:grid-cols-3"><StatCard label="Invoiced" value={formatMinorMoney(data.comparison.invoiced_minor,currency)} hint={changeText(data.comparison.invoiced_change_percent)}/><StatCard label="Net collected" value={formatMinorMoney(data.comparison.net_collected_minor,currency)} hint={changeText(data.comparison.collected_change_percent)}/><StatCard label="Appointments" value={data.comparison.appointments} hint={changeText(data.comparison.appointments_change_percent)}/></div></section>
      <div className="mg-card mb-6"><h3 className="mb-4 font-bold text-mg-navy">Revenue and collections trend</h3><div className="h-72" role="img" aria-label="Daily invoiced and collected revenue chart"><ResponsiveContainer width="100%" height="100%"><AreaChart data={data.trend}><CartesianGrid strokeDasharray="3 3"/><XAxis dataKey="date" tick={{fontSize:11}}/><YAxis/><Tooltip formatter={(value) => formatMoney(value,currency)}/><Legend/><Area type="monotone" dataKey="invoiced" name="Invoiced" stroke="#2090cf" fill="#dbeafe"/><Area type="monotone" dataKey="collected" name="Collected" stroke="#16a34a" fill="#dcfce7"/></AreaChart></ResponsiveContainer></div></div>
      <div className="mb-6 grid grid-cols-2 gap-4 md:grid-cols-4"><StatCard label="Appointments" value={kpis.appointments}/><StatCard label="Completion rate" value={`${kpis.completion_rate}%`}/><StatCard label="New patients" value={kpis.new_patients}/><StatCard label="Returning patients" value={kpis.returning_patients}/><StatCard label="No shows" value={kpis.no_show}/><StatCard label="Booked hours" value={(kpis.booked_minutes/60).toFixed(1)}/><StatCard label="Utilization" value={kpis.utilization_rate == null ? "Not available" : `${kpis.utilization_rate}%`} hint={`${(kpis.capacity_minutes/60).toFixed(1)} capacity hours`}/><StatCard label="Active doctors" value={kpis.active_doctors}/></div>
      <div className="mb-6 grid gap-5 lg:grid-cols-2"><section className="mg-card" aria-labelledby="followup-heading"><h3 id="followup-heading" className="mb-3 font-bold text-mg-navy">Follow-up funnel</h3><div className="grid grid-cols-2 gap-3 sm:grid-cols-4"><StatCard label="Due" value={kpis.followups}/><StatCard label="Converted" value={kpis.followups_converted}/><StatCard label="Completed" value={kpis.followups_completed}/><StatCard label="Missed" value={kpis.followups_missed}/></div></section><section className="mg-card" aria-labelledby="chain-heading"><h3 id="chain-heading" className="mb-3 font-bold text-mg-navy">Treatment-chain completion</h3><div className="grid grid-cols-3 gap-3"><StatCard label="Started" value={kpis.treatment_chains_started}/><StatCard label="Completed" value={kpis.treatment_chains_completed}/><StatCard label="Completion" value={`${chainCompletion}%`}/></div></section></div>
      {data.gst?.applicable && <section className="mg-card mb-6" aria-labelledby="gst-heading">
        <div className="mb-4 flex flex-wrap items-start justify-between gap-3"><div><h3 id="gst-heading" className="font-bold text-mg-navy">GST report</h3><p className="text-xs text-slate-500">Invoice-date GST register for {data.gst.registrations?.join(", ") || "the selected clinic"}. Completed refund tax is shown as an estimated reversal.</p></div><span className="rounded-full bg-emerald-50 px-3 py-1 text-xs font-semibold text-emerald-700">{data.gst.summary.invoice_count} GST invoice{data.gst.summary.invoice_count === 1 ? "" : "s"}</span></div>
        <div className="mb-5 grid gap-3 sm:grid-cols-2 lg:grid-cols-4 xl:grid-cols-7"><StatCard label="Taxable value" value={formatMinorMoney(data.gst.summary.taxable_minor,currency)}/><StatCard label="CGST" value={formatMinorMoney(data.gst.summary.cgst_minor,currency)}/><StatCard label="SGST" value={formatMinorMoney(data.gst.summary.sgst_minor,currency)}/><StatCard label="IGST" value={formatMinorMoney(data.gst.summary.igst_minor,currency)}/><StatCard label="Other tax" value={formatMinorMoney(data.gst.summary.other_tax_minor,currency)}/><StatCard label="Tax reversed" value={formatMinorMoney(data.gst.summary.tax_reversed_minor,currency)}/><StatCard label="Net GST" value={formatMinorMoney(data.gst.summary.net_gst_minor,currency)}/></div>
        <div className="overflow-x-auto"><table className="w-full text-sm"><thead><tr className="border-b text-left text-xs uppercase text-slate-500"><th className="pb-2">Invoice</th><th className="pb-2">Date</th><th className="pb-2">Branch</th><th className="pb-2">GSTIN</th><th className="pb-2 text-right">Taxable</th><th className="pb-2 text-right">CGST</th><th className="pb-2 text-right">SGST</th><th className="pb-2 text-right">IGST</th><th className="pb-2 text-right">GST total</th></tr></thead><tbody>{data.gst.invoices.map((row) => <tr className="border-b border-slate-100" key={row.invoice_id}><td className="py-2 font-semibold text-mg-navy">{row.invoice_number}</td><td>{row.invoice_date}</td><td>{row.branch_name}</td><td className="font-mono text-xs">{row.gstin}</td><td className="text-right">{formatMinorMoney(row.taxable_minor,currency)}</td><td className="text-right">{formatMinorMoney(row.cgst_minor,currency)}</td><td className="text-right">{formatMinorMoney(row.sgst_minor,currency)}</td><td className="text-right">{formatMinorMoney(row.igst_minor,currency)}</td><td className="text-right font-semibold">{formatMinorMoney(row.gst_minor,currency)}</td></tr>)}{!data.gst.invoices.length && <tr><td colSpan="9" className="py-6 text-center text-slate-400">No GST invoices in this period.</td></tr>}</tbody></table></div>
        <p className="mt-3 text-xs text-slate-500">The main Export CSV button includes the GST summary and complete invoice-level GST register for the selected filters.</p>
      </section>}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">{dimensions.map((kind) => <div className="mg-card" key={kind}><h3 className="mb-3 font-bold capitalize text-mg-navy">By {kind.replace("_"," ")}</h3><div className="overflow-x-auto"><table className="w-full text-sm"><thead><tr className="text-left text-xs text-slate-500"><th scope="col" className="pb-2">Name</th><th scope="col" className="pb-2 text-right">Invoiced</th><th scope="col" className="pb-2 text-right">Collected</th></tr></thead><tbody>{(data.breakdowns[kind]||[]).slice(0,10).map((row) => <tr key={row.id} className="border-t border-slate-100"><td className="py-2 font-medium text-mg-navy">{row.label}</td><td className="py-2 text-right">{formatMoney(row.invoiced,currency)}</td><td className="py-2 text-right">{formatMoney(row.collected,currency)}</td></tr>)}{!data.breakdowns[kind]?.length && <tr><td colSpan="3" className="py-5 text-center text-slate-400">No data in this period.</td></tr>}</tbody></table></div></div>)}</div>
      <details className="mg-card mt-6 text-sm"><summary className="cursor-pointer font-semibold text-mg-navy">Report definitions</summary><dl className="mt-3 space-y-2">{Object.entries(data.meta.definitions).map(([key,value]) => <div key={key}><dt className="font-medium capitalize">{key}</dt><dd className="text-slate-500">{value}</dd></div>)}</dl></details>
    </>}
  </section></DashboardLayout>;
}
