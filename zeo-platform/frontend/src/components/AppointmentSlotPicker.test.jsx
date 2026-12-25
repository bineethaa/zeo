import React, { act } from "react";
import { createRoot } from "react-dom/client";
import { AppointmentSlotPicker } from "./AppointmentSlotPicker";
import api from "../lib/api";

jest.mock("../lib/api", () => ({ __esModule: true, default: { get: jest.fn() }, apiErrorMessage: () => "Unable to load" }));
beforeEach(() => { global.IS_REACT_ACT_ENVIRONMENT = true; });
afterEach(() => { delete global.IS_REACT_ACT_ENVIRONMENT; });

test("changing the doctor clears the selected slot and never shows stale times", async () => {
  const host = document.createElement("div"); document.body.appendChild(host);
  const root = createRoot(host); const onSelect = jest.fn();
  api.get.mockResolvedValue({ data: { slots: [{ start: "2099-01-01T10:00:00Z", local_start: "2099-01-01T15:30:00", timezone: "Asia/Kolkata" }] } });
  await act(async () => root.render(<AppointmentSlotPicker clinicId="c" doctorId="d" serviceId="s" onSelect={onSelect} />));
  await act(async () => host.querySelector("button").click());
  expect(onSelect.mock.calls.at(-1)[0].start).toBe("2099-01-01T10:00:00Z");
  api.get.mockImplementation(() => new Promise(() => {}));
  await act(async () => root.render(<AppointmentSlotPicker clinicId="c" doctorId="other" serviceId="s" onSelect={onSelect} />));
  expect(onSelect.mock.calls.at(-1)[0]).toBeNull();
  expect(host.querySelectorAll("button").length).toBe(0);
  await act(async () => root.unmount()); host.remove();
});

test("proposed block excludes partial overlaps but keeps adjacent slots", async () => {
  const host = document.createElement("div"); document.body.appendChild(host); const root = createRoot(host);
  api.get.mockResolvedValue({data:{slots:[
    {start:"2099-01-01T09:30:00Z",end:"2099-01-01T10:00:00Z",local_start:"2099-01-01T09:30:00"},
    {start:"2099-01-01T10:00:00Z",end:"2099-01-01T10:30:00Z",local_start:"2099-01-01T10:00:00"},
    {start:"2099-01-01T10:30:00Z",end:"2099-01-01T11:00:00Z",local_start:"2099-01-01T10:30:00"},
    {start:"2099-01-01T11:00:00Z",end:"2099-01-01T11:30:00Z",local_start:"2099-01-01T11:00:00"}
  ]}});
  await act(async () => root.render(<AppointmentSlotPicker clinicId="c" doctorId="d" serviceId="s" onSelect={() => {}} excludedRange={{start_datetime:"2099-01-01T10:15:00Z",end_datetime:"2099-01-01T11:00:00Z"}} />));
  expect([...host.querySelectorAll("button")].map(b => b.textContent)).toEqual(["9:30 AM","11:00 AM"]);
  await act(async () => root.unmount()); host.remove();
});
