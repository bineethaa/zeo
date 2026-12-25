import { draftKey, readDraft, rememberDraft, forgetDraft } from "./encounterDrafts";
test("draft is recoverable only for the same user, clinic and encounter", () => {
  const key = draftKey({ user_id: "u", clinic_id: "c" }, "e");
  rememberDraft(key, { form: { symptoms: "synthetic" } });
  expect(readDraft(key).form.symptoms).toBe("synthetic");
  expect(readDraft(draftKey({ user_id: "other", clinic_id: "c" }, "e"))).toBeNull();
  expect(readDraft(draftKey({ user_id: "u", clinic_id: "other" }, "e"))).toBeNull();
  forgetDraft(key); expect(readDraft(key)).toBeNull();
});
test("draft expires and anonymous identities cannot store drafts", () => {
  const clock = jest.spyOn(Date, "now").mockReturnValue(1000);
  rememberDraft("expires", { form: {} });
  clock.mockReturnValue(1000 + 31 * 60 * 1000);
  expect(readDraft("expires")).toBeNull();
  expect(draftKey(null, "e")).toBeNull();
  rememberDraft(null, { secret: true }); expect(readDraft(null)).toBeNull();
  clock.mockRestore();
});
