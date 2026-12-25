import { isPortalWorkspaceDenied } from "./workspaceAccess";

test.each(["patient", "guest", "parent", "child", "therapist", "special_educator", "teacher", "caregiver", "school_admin"])("%s cannot bypass staff roles with a shared permission", role => {
  expect(isPortalWorkspaceDenied(role, ["clinic_admin", "nurse"], true)).toBe(true);
  expect(isPortalWorkspaceDenied(role, undefined, true)).toBe(true);
});

test.each(["clinic_admin", "doctor", "receptionist", "nurse", "custom_staff"])("%s retains permission-based staff delegation", role => {
  expect(isPortalWorkspaceDenied(role, ["clinic_admin"], true)).toBe(false);
});

test("explicit patient portal routes remain available", () => {
  expect(isPortalWorkspaceDenied("patient", ["patient"], true)).toBe(false);
  expect(isPortalWorkspaceDenied("patient", ["patient"], false)).toBe(false);
});
