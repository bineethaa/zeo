import React, { act } from "react";
import { createRoot } from "react-dom/client";
import { DoctorBlockedTab } from "./DoctorBlockedTab";
import api from "../lib/api";

jest.mock("../lib/api", () => ({ __esModule: true, default: { post: jest.fn(), delete: jest.fn() }, apiErrorMessage: e => e.response?.data?.detail?.message || "Failed" }));
jest.mock("../lib/permissions", () => ({ useCan: () => true }));
jest.mock("sonner", () => ({ toast: { success: jest.fn() } }));
let host, root;
beforeEach(() => { global.IS_REACT_ACT_ENVIRONMENT = true; host = document.createElement("div"); document.body.appendChild(host); root = createRoot(host); jest.clearAllMocks(); });
afterEach(async () => { await act(async () => root.unmount()); host.remove(); delete global.IS_REACT_ACT_ENVIRONMENT; });
async function fill(id, value) {
  await act(async () => { const input = host.querySelector(`[data-testid="${id}"]`); Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, value); input.dispatchEvent(new Event("input", { bubbles: true })); });
}
async function review() {
  await fill("blk-start", "2099-01-01T10:00"); await fill("blk-end", "2099-01-01T11:00");
  await act(async () => host.querySelector("form").dispatchEvent(new Event("submit", { bubbles: true, cancelable: true })));
}
async function click(text) { await act(async () => [...host.querySelectorAll("button")].find(b => b.textContent === text).click()); }

test("admin submits aware timestamps and can save without a reason", async () => {
  api.post.mockResolvedValue({ data: { appointments: [] } });
  const onChange = jest.fn();
  await act(async () => root.render(<DoctorBlockedTab doctorId="d" blocked={[]} onChange={onChange} />));
  expect(host.querySelector('[data-testid="blk-reason"]').required).toBe(false);
  await review();
  expect(api.post.mock.calls[0]).toEqual(["/clinic/doctors-x/d/blocked-slots/preview", expect.objectContaining({ start_datetime: new Date("2099-01-01T10:00").toISOString(), reason: "" })]);
  await click("Save block");
  expect(api.post.mock.calls[1][1]).toMatchObject({ keep_existing: false, acknowledged_appointment_ids: [] });
  expect(onChange).toHaveBeenCalledTimes(1);
});

test("newly affected appointments replace stale review before explicit keep", async () => {
  const a = { appointment_id: "a", patient_name: "Patient A", appointment_datetime: "2099-01-01T10:00:00Z", status: "Confirmed" };
  api.post.mockResolvedValueOnce({ data: { appointments: [] } }).mockRejectedValueOnce({ response: { data: { detail: { message: "Review again", appointments: [a] } } } }).mockResolvedValueOnce({data:{}});
  await act(async () => root.render(<DoctorBlockedTab doctorId="d" blocked={[]} onChange={() => {}} />));
  await review(); await click("Save block");
  expect(host.textContent).toContain("Patient A");
  await click("Keep existing appointments & block new bookings");
  expect(api.post.mock.calls[2][1]).toMatchObject({ keep_existing: true, acknowledged_appointment_ids: ["a"] });
});

test("doctor cancellation is confirmed and uses own block scope", async () => {
  const a = { appointment_id: "a", patient_name: "Patient A", appointment_datetime: "2099-01-01T10:00:00Z", status: "Confirmed" };
  api.post.mockResolvedValueOnce({ data: { appointments: [a] } }).mockResolvedValueOnce({data:{}}).mockResolvedValueOnce({data:{appointments:[]}});
  const onChange = jest.fn();
  await act(async () => root.render(<DoctorBlockedTab doctorId="d" blocked={[]} onChange={onChange} selfService />));
  await review(); await click("Cancel appointment");
  expect(api.post).toHaveBeenCalledTimes(1);
  await click("Confirm cancellation");
  expect(api.post.mock.calls[1][0]).toBe("/clinic/doctors-x/me/blocked-slots/cancel-appointment");
  expect(api.post.mock.calls[1][1]).toMatchObject({ appointment_id: "a" });
  expect(host.textContent).toContain("0 affected appointments");
  expect(onChange).not.toHaveBeenCalled();
});

test("lost cancellation response refreshes affected records and preserves the draft", async () => {
  const a = { appointment_id: "a", patient_name: "Patient A", appointment_datetime: "2099-01-01T10:00:00Z", status: "Confirmed" };
  api.post.mockResolvedValueOnce({ data: { appointments: [a] } }).mockRejectedValueOnce(new Error("Network Error")).mockResolvedValueOnce({data:{appointments:[]}});
  const onChange = jest.fn();
  await act(async () => root.render(<DoctorBlockedTab doctorId="d" blocked={[]} onChange={onChange} selfService />));
  await review(); await click("Cancel appointment"); await click("Confirm cancellation");
  expect(host.textContent).toContain("0 affected appointments");
  expect(host.querySelector('[data-testid="blk-start"]').value).toBe("2099-01-01T10:00");
  expect(host.querySelector('[role="dialog"]')).toBeNull();
  expect(onChange).not.toHaveBeenCalled();
});
