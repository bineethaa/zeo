import { beginStaffActivity, clearStaffActivity, idleExpired, recordStaffActivity, STAFF_IDLE_MS } from "./staffIdle";

beforeEach(() => sessionStorage.clear());

test("expires exactly at 60 minutes; expired activity cannot revive it", () => {
  beginStaffActivity({ role: "doctor" }, 1000);
  expect(idleExpired(1000 + STAFF_IDLE_MS - 1)).toBe(false);
  expect(idleExpired(1000 + STAFF_IDLE_MS)).toBe(true);
  expect(recordStaffActivity(1000 + STAFF_IDLE_MS)).toBe(false);
});

test("real activity renews the local deadline", () => {
  beginStaffActivity({ role: "receptionist" }, 1000);
  expect(recordStaffActivity(1000 + 30 * 60 * 1000)).toBe(true);
  expect(idleExpired(1000 + STAFF_IDLE_MS)).toBe(false);
});

test.each(["patient", "guest"])("%s keeps existing policy", role => {
  beginStaffActivity({ role }, 1000);
  expect(idleExpired(1000 + STAFF_IDLE_MS)).toBe(false);
});

test("logout removes staff activity", () => {
  beginStaffActivity({ role: "custom_staff" }, 1000);
  clearStaffActivity();
  expect(idleExpired(1000 + STAFF_IDLE_MS)).toBe(false);
});
