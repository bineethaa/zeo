import { isTerminalAppointment } from "./appointmentPolicy";

test.each(["Rescheduled", " rescheduled ", "Expired", "Completed", "Cancelled", "No_Show", "Deleted"])("%s cannot start an encounter", (status) => {
  expect(isTerminalAppointment(status)).toBe(true);
});

test.each(["Scheduled", "Confirmed", "Checked In", "In Consultation"])("%s remains actionable", (status) => {
  expect(isTerminalAppointment(status)).toBe(false);
});
