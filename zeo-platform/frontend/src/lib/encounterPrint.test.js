import {encounterDocumentHtml} from "./encounterPrint";
import {openPrintDocument, invoiceDocumentHtml} from "./invoicePrint";

test("consultation print includes clinical details and prescription but excludes confidential fields",()=>{
  const html=encounterDocumentHtml({patient:{name:"Patient <script>"},doctor:{name:"Doctor"}}, {created_at:"2026-01-01",chief_complaint:"Pain",symptoms:"History",diagnosis:"Diagnosis",clinical_notes:"Patient summary",internal_notes:"SECRET_NOTE",body_charts:[{notes:"SECRET_CANVAS"}],vitals:{bp:"120/80",temp:98.6}}, [{medicine_name:"Medicine",instructions:"After meals",duration:"5 days"}]);
  expect(html).toContain("120/80");expect(html).toContain("After meals");expect(html).toContain("Patient summary");
  expect(html).toContain("&lt;script&gt;");expect(html).not.toContain("SECRET_NOTE");expect(html).not.toContain("SECRET_CANVAS");
});

test("print retains window handle and removes its opener",async()=>{
  const popup={opener:window,document:{write:jest.fn(),close:jest.fn(),images:[]},focus:jest.fn(),print:jest.fn()};
  const spy=jest.spyOn(window,"open").mockReturnValue(popup);
  openPrintDocument("<html>Print</html>"); await Promise.resolve();await Promise.resolve();await Promise.resolve();
  expect(spy).toHaveBeenCalledWith("","_blank");expect(popup.opener).toBeNull();expect(popup.document.write).toHaveBeenCalled();expect(popup.print).toHaveBeenCalled();spy.mockRestore();
});

test("blocked popups produce actionable feedback",()=>{
 const spy=jest.spyOn(window,"open").mockReturnValue(null);
 expect(()=>openPrintDocument("hello")).toThrow("allow pop-ups");spy.mockRestore();
});

test("invoice print uses minor units and escaped customer details",()=>{
 const html=invoiceDocumentHtml({currency:"INR",invoice_number:"INV-001",invoice_date:"2026-01-01",status:"Issued",template_snapshot:{legal_name:"MediGenie Clinic",address:"Clinic Road",gstin:"29ABCDE1234F1Z5",drug_license_number:"DL-20B-123",state_code:"29"},patient_snapshot:{name:"<img onerror=evil>"},place_of_supply:"Karnataka (29)",subtotal_minor:10000,discount_minor:1000,tax_minor:1620,total_minor:10620,balance_minor:9620,paid_minor:1000,items:[{description:"Medicine",hsn_sac:"3004",quantity:1,unit_price_minor:10000,subtotal_minor:10000,discount_minor:1000,taxable_minor:9000,tax_rate:18,cgst_minor:810,sgst_minor:810,igst_minor:0,total_minor:10620}]});
 expect(html).toContain("106.20");expect(html).toContain("96.20");expect(html).not.toContain("<img onerror");
 expect(html).toContain("Drug Licence No:");expect(html).toContain("DL-20B-123");expect(html).toContain("29ABCDE1234F1Z5");
 expect(html).toContain("HSN/SAC");expect(html).toContain("3004");expect(html).toContain("Taxable value");expect(html).toContain("90.00");
 expect(html).toContain("CGST");expect(html).toContain("SGST");expect(html).toContain("Authorised signatory");
});
