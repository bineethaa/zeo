import { formatDoctorName } from "./displayNames";

test("formats doctor names without duplicating an existing title", () => {
  expect(formatDoctorName("Asha Rao")).toBe("Dr. Asha Rao");
  expect(formatDoctorName("Dr. Asha Rao")).toBe("Dr. Asha Rao");
  expect(formatDoctorName("Prof. Dr. Asha Rao", "Prof. Dr.")).toBe("Prof. Dr. Asha Rao");
  expect(formatDoctorName("Neha Kapoor", "Consultant Dr.")).toBe("Consultant Dr. Neha Kapoor");
});
