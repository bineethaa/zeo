import React, { act } from "react";
import { createRoot } from "react-dom/client";
import { AuthProvider } from "./auth";
import api from "./api";
import { STAFF_IDLE_MS } from "./staffIdle";

jest.mock("./api", () => ({ __esModule: true, default: { get: jest.fn(), post: jest.fn() } }));

let host, root;
const user = { user_id: "qa-staff", email: "qa@example.invalid", role: "doctor", clinic_id: "qa" };
beforeEach(() => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  jest.useFakeTimers();
  sessionStorage.clear();
  jest.clearAllMocks();
  api.get.mockResolvedValue({ data: user });
  api.post.mockResolvedValue({ data: { user, token: "new-test-token" } });
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
});
afterEach(async () => {
  await act(async () => root.unmount());
  host.remove();
  jest.useRealTimers();
  delete global.IS_REACT_ACT_ENVIRONMENT;
});

test("idle lock preserves the mounted draft and same-user reauthentication restores it", async () => {
  await act(async () => root.render(<AuthProvider><textarea aria-label="Draft" defaultValue="Unsaved clinical note" /></AuthProvider>));
  const draft = host.querySelector("textarea");
  await act(async () => jest.advanceTimersByTime(STAFF_IDLE_MS - 1000));
  expect(host.querySelector('[role="dialog"]')).toBeNull();
  expect(api.post).not.toHaveBeenCalled(); // polling never renews an idle session
  await act(async () => jest.advanceTimersByTime(1000));
  expect(host.querySelector('[role="dialog"]')).not.toBeNull();
  expect(draft.parentElement.hidden).toBe(true);
  await act(async () => host.querySelector("form").dispatchEvent(new Event("submit", { bubbles: true, cancelable: true })));
  expect(host.querySelector('[role="dialog"]')).toBeNull();
  expect(host.querySelector("textarea")).toBe(draft);
  expect(draft.value).toBe("Unsaved clinical note");
  expect(draft.parentElement.hidden).toBe(false);
});

test("server expiry locks immediately and changed identity cannot reveal the draft", async () => {
  await act(async () => root.render(<AuthProvider><textarea defaultValue="Private draft" /></AuthProvider>));
  await act(async () => window.dispatchEvent(new Event("mg-session-expired")));
  api.post.mockResolvedValue({ data: { user: { ...user, user_id: "different" }, token: "wrong-token" } });
  await act(async () => host.querySelector("form").dispatchEvent(new Event("submit", { bubbles: true, cancelable: true })));
  expect(host.querySelector('[role="dialog"]')).not.toBeNull();
  expect(host.querySelector('[role="alert"]').textContent).toMatch(/access changed/);
  expect(sessionStorage.getItem("mg_token")).toBeNull();
});

test("patient does not get a staff inactivity lock", async () => {
  api.get.mockResolvedValue({ data: { ...user, role: "patient" } });
  await act(async () => root.render(<AuthProvider><div>Patient portal</div></AuthProvider>));
  await act(async () => jest.advanceTimersByTime(STAFF_IDLE_MS * 2));
  expect(host.querySelector('[role="dialog"]')).toBeNull();
});
