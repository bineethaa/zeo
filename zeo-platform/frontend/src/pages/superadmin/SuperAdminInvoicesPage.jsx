import React, { useEffect, useState } from "react";
import { DashboardLayout } from "../../components/DashboardLayout";
import api from "../../lib/api";
import { toast } from "sonner";
import { links } from "./SuperAdminPages";
import { Plus, X, Receipt } from "lucide-react";
import { EmptyState } from "../../components/Common";

export function SuperAdminInvoicesPage() {
  const [invoices, setInvoices] = useState([]);
  const [clinics, setClinics] = useState([]);
  const [loading, setLoading] = useState(false);
  const [showModal, setShowModal] = useState(false);
  const [selectedInvoice, setSelectedInvoice] = useState(null);

  useEffect(() => {
    loadInvoices();
    api.get("/admin/clinics").then(r => setClinics(r.data)).catch(()=>{});
  }, []);

  const loadInvoices = async () => {
    setLoading(true);
    try {
      const res = await api.get("/admin/invoices");
      setInvoices(res.data);
    } catch(e) {}
    setLoading(false);
  };

  return (
    <DashboardLayout links={links} title="Platform Invoices">
      <div className="flex justify-between items-center mb-6">
        <h2 className="text-xl font-bold text-mg-navy">Invoices Sent to Clinics</h2>
        <button onClick={() => { setSelectedInvoice(null); setShowModal(true); }} className="mg-btn-primary text-sm flex items-center gap-1">
          <Plus className="w-4 h-4"/> Create Invoice
        </button>
      </div>

      <div className="mg-card">
        {loading ? (
          <div className="p-8 text-center text-slate-500">Loading invoices...</div>
        ) : invoices.length === 0 ? (
          <EmptyState title="No platform invoices" message="You haven't generated any invoices to clinics yet." />
        ) : (
          <table className="w-full text-sm">
            <thead className="text-left text-xs uppercase tracking-wider text-slate-500 border-b border-slate-100">
              <tr>
                <th className="py-3">Invoice No</th>
                <th>Clinic</th>
                <th>Date</th>
                <th className="text-right">Total</th>
                <th className="text-right">Balance</th>
                <th>Status</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {invoices.map(i => (
                <tr key={i.invoice_id} className="hover:bg-slate-50">
                  <td className="py-3 font-semibold text-mg-navy">{i.invoice_number}</td>
                  <td>{i.clinic?.name || "Unknown"}</td>
                  <td className="text-slate-500">{new Date(i.invoice_date).toLocaleDateString()}</td>
                  <td className="text-right font-semibold">₹{i.total}</td>
                  <td className="text-right text-orange-600 font-semibold">₹{i.balance_amount}</td>
                  <td><span className={`mg-status mg-status-${i.status.toLowerCase()}`}>{i.status}</span></td>
                  <td>
                    <button onClick={() => { setSelectedInvoice(i); setShowModal(true); }} className="text-xs text-mg-medical font-semibold hover:underline">Manage</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {showModal && (
        <InvoiceModal 
          invoice={selectedInvoice} 
          clinics={clinics} 
          onClose={() => setShowModal(false)} 
          onSave={() => { setShowModal(false); loadInvoices(); }} 
        />
      )}
    </DashboardLayout>
  );
}

function InvoiceModal({ invoice, clinics, onClose, onSave }) {
  const isEdit = !!invoice;
  const [form, setForm] = useState({
    clinic_id: invoice?.clinic_id || "",
    notes: invoice?.notes || "",
    due_date: invoice?.due_date || "",
    paid_amount: invoice?.paid_amount || 0,
    status: invoice?.status || "Pending",
  });
  const [items, setItems] = useState(invoice?.items || [{ description: "Monthly Subscription", quantity: 1, unit_price: 0, tax_rate: 0 }]);
  const [discount, setDiscount] = useState(invoice?.discount || 0);

  const addItem = () => setItems([...items, { description: "", quantity: 1, unit_price: 0, tax_rate: 0 }]);
  const updateItem = (idx, field, val) => {
    const newItems = [...items];
    newItems[idx][field] = val;
    setItems(newItems);
  };
  const removeItem = (idx) => setItems(items.filter((_, i) => i !== idx));
  const subtotal = items.reduce((sum, it) => sum + (it.quantity * it.unit_price * (1 + it.tax_rate/100)), 0);
  const total = Math.max(0, subtotal - discount).toFixed(2);

  const save = async () => {
    try {
      if (isEdit) {
        const updatePayload = {
          paid_amount: Number(form.paid_amount),
          notes: form.notes,
          due_date: form.due_date
        };
        // Only send status if explicitly changing it to Cancelled or resetting it, 
        // otherwise let the backend calculate Partial/Paid based on paid_amount.
        if (form.status === "Cancelled") updatePayload.status = "Cancelled";
        
        await api.patch(`/admin/invoices/${invoice.invoice_id}`, updatePayload);
        toast.success("Invoice updated");
      } else {
        if (!form.clinic_id) return toast.error("Select a clinic");
        if (items.length === 0) return toast.error("Add at least one item");
        await api.post("/admin/invoices", {
          clinic_id: form.clinic_id,
          items,
          discount: Number(discount),
          notes: form.notes,
          due_date: form.due_date
        });
        toast.success("Invoice created");
      }
      onSave();
    } catch(e) { toast.error("Failed to save invoice"); }
  };

  return (
    <div className="fixed inset-0 bg-black/50 z-50 flex items-center justify-center p-4">
      <div className="bg-white rounded-2xl p-6 w-full max-w-2xl max-h-[90vh] overflow-y-auto">
        <div className="flex justify-between items-center mb-4">
          <h3 className="font-bold text-mg-navy">{isEdit ? `Manage Invoice: ${invoice.invoice_number}` : "Create Platform Invoice"}</h3>
          <button onClick={onClose}><X className="w-5 h-5 text-slate-400"/></button>
        </div>

        <div className="space-y-4">
          {!isEdit && (
            <div>
              <label className="text-xs font-bold uppercase text-slate-500 mb-1 block">Clinic</label>
              <select className="mg-input w-full" value={form.clinic_id} onChange={e=>setForm({...form, clinic_id: e.target.value})}>
                <option value="">Select Clinic</option>
                {clinics.map(c => <option key={c.clinic_id} value={c.clinic_id}>{c.name}</option>)}
              </select>
            </div>
          )}

          {!isEdit ? (
            <div className="space-y-3 bg-slate-50 p-4 rounded-xl border border-slate-100">
              <label className="text-xs font-bold uppercase text-slate-500 block">Line Items</label>
              {items.map((it, idx) => (
                <div key={idx} className="flex gap-2 items-center">
                  <input className="mg-input flex-1" placeholder="Desc" value={it.description} onChange={e => updateItem(idx, "description", e.target.value)} />
                  <input className="mg-input w-16" type="number" placeholder="Qty" value={it.quantity} onChange={e => updateItem(idx, "quantity", Number(e.target.value))} />
                  <input className="mg-input w-24" type="number" placeholder="Price" value={it.unit_price} onChange={e => updateItem(idx, "unit_price", Number(e.target.value))} />
                  <input className="mg-input w-20" type="number" placeholder="Tax %" value={it.tax_rate} onChange={e => updateItem(idx, "tax_rate", Number(e.target.value))} />
                  {items.length > 1 && <button onClick={() => removeItem(idx)} className="text-red-500">x</button>}
                </div>
              ))}
              <button onClick={addItem} className="text-xs text-mg-medical hover:underline">+ Add Item</button>
            </div>
          ) : (
             <div className="text-sm">
               <div className="font-bold mb-2">Total Amount: ₹{invoice.total}</div>
               <div>Balance Due: ₹{invoice.balance_amount}</div>
             </div>
          )}

          <div className="grid grid-cols-2 gap-4">
            {!isEdit && (
              <div>
                <label className="text-xs font-bold uppercase text-slate-500 mb-1 block">Discount (₹)</label>
                <input type="number" className="mg-input w-full" value={discount} onChange={e=>setDiscount(Number(e.target.value))} />
              </div>
            )}
            <div>
              <label className="text-xs font-bold uppercase text-slate-500 mb-1 block">Due Date</label>
              <input type="date" className="mg-input w-full" value={form.due_date} onChange={e=>setForm({...form, due_date: e.target.value})} />
            </div>
            {isEdit && (
              <>
                <div>
                  <label className="text-xs font-bold uppercase text-slate-500 mb-1 block">Update Paid Amount (₹)</label>
                  <input type="number" className="mg-input w-full" value={form.paid_amount} onChange={e=>setForm({...form, paid_amount: Number(e.target.value)})} />
                </div>
                <div>
                  <label className="text-xs font-bold uppercase text-slate-500 mb-1 block">Status</label>
                  <select className="mg-input w-full" value={form.status} onChange={e=>setForm({...form, status: e.target.value})}>
                     <option>Pending</option><option>Partial</option><option>Paid</option><option>Cancelled</option>
                  </select>
                </div>
              </>
            )}
            <div className="col-span-2">
              <label className="text-xs font-bold uppercase text-slate-500 mb-1 block">Notes</label>
              <textarea className="mg-input w-full" rows={2} value={form.notes} onChange={e=>setForm({...form, notes: e.target.value})} />
            </div>
          </div>

          {!isEdit && (
             <div className="text-right font-bold text-lg text-mg-navy mt-4 border-t pt-4">
               Final Total: ₹{total}
             </div>
          )}

          <div className="flex gap-2 justify-end mt-6">
            <button onClick={onClose} className="mg-btn-secondary">Cancel</button>
            <button onClick={save} className="mg-btn-primary">{isEdit ? "Update Invoice" : "Generate Invoice"}</button>
          </div>
        </div>
      </div>
    </div>
  );
}