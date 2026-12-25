import React, { act } from "react";
import { createRoot } from "react-dom/client";
import api from "../../lib/api";
import { TreatmentChainList, TreatmentChainDetail } from "./TreatmentChainPages";
jest.mock("../../lib/api", () => ({ __esModule: true, default: { get: jest.fn() } }));
jest.mock("./DoctorPages", () => ({ links: [] }));
jest.mock("react-router-dom", () => ({
  Link: ({ to, children, ...props }) => <a href={to} {...props}>{children}</a>,
  useParams: () => ({ chainId: "c" }),
  useSearchParams: () => [new URLSearchParams("q=QA&date_from=2026-09-01&time_from=09%3A00"), jest.fn()],
}), { virtual: true });
jest.mock("../../components/DashboardLayout", () => ({ DashboardLayout: ({ children }) => <main>{children}</main> }));
let host, root;
beforeEach(() => { global.IS_REACT_ACT_ENVIRONMENT = true; host = document.createElement("div"); root = createRoot(host); api.get.mockReset(); });
afterEach(async () => { await act(async () => root.unmount()); delete global.IS_REACT_ACT_ENVIRONMENT; });
test("list retains query filters and provides clickable chain links", async () => {
  api.get.mockResolvedValue({ data: { items: [{ chain_id: "c", title: "QA chain", patient: { name: "QA patient" }, encounter_count: 2, status: "Open" }], doctor: { doctor_id: "d", name: "QA doctor" }, total: 1, page: 1, limit: 25, timezone: "Asia/Kolkata" } });
  await act(async () => root.render(<TreatmentChainList />));
  expect(api.get.mock.calls[0][1].params).toMatchObject({ q: "QA", date_from: "2026-09-01", time_from: "09:00" });
  expect(host.querySelector('input[type="time"]').value).toBe("09:00");
  expect(host.querySelector('a[href^="/doctor/chains/c"]').textContent).toBe("QA chain");
});
test("detail exposes patient and linked encounter, not a dead-end card", async () => {
  api.get.mockResolvedValue({ data: { chain: { title: "QA chain", status: "Closed" }, doctor: { name: "Doctor" }, patient: { patient_id: "p", name: "Patient" }, encounters: [{ encounter_id: "e", status: "Completed", diagnosis: "Synthetic only" }], total: 1, page: 1, limit: 25, timezone: "Asia/Kolkata" } });
  await act(async () => root.render(<TreatmentChainDetail />));
  expect(host.querySelector('a[href="/doctor/patients/p"]')).not.toBeNull();
  expect(host.querySelector('a[href="/doctor/encounter/e"]')).not.toBeNull();
  expect(host.textContent).toContain("Synthetic only");
});
test("inaccessible detail displays safe error without record data", async () => {
  api.get.mockRejectedValue({ response: { status: 404 }, message: "sensitive transport text" });
  await act(async () => root.render(<TreatmentChainDetail />));
  expect(host.querySelector('[role="alert"]').textContent).toContain("not found");
  expect(host.textContent).not.toContain("sensitive transport text");
});
