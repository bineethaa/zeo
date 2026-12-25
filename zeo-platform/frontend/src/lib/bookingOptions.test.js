import { effectiveBookingPrice } from "./bookingOptions";

test("uses a doctor-service custom fee and otherwise falls back to the service price", () => {
  const services = [{ service_id: "service", price: 700 }];
  expect(effectiveBookingPrice(services, [], "doctor", "service")).toBe(700);
  expect(effectiveBookingPrice(services, [
    { doctor_id: "doctor", service_id: "service", custom_fee: 900 },
  ], "doctor", "service")).toBe(900);
});
