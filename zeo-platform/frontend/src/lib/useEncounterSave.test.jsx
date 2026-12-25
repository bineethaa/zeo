import React, { act } from "react";
import { createRoot } from "react-dom/client";
import { useEncounterSave } from "./useEncounterSave";

let host, root, state;
function Harness() {
  state = useEncounterSave();
  return <><textarea defaultValue="Synthetic unsaved note" /><div role="alert">{state.saveError}</div></>;
}
beforeEach(async () => {
  global.IS_REACT_ACT_ENVIRONMENT = true;
  host = document.createElement("div");
  root = createRoot(host);
  await act(async () => root.render(<Harness />));
});
afterEach(async () => {
  await act(async () => root.unmount());
  delete global.IS_REACT_ACT_ENVIRONMENT;
});

test("network failure is visible, preserves the draft and permits retry", async () => {
  let result;
  await act(async () => { result = await state.runSave(() => Promise.reject(new Error("private payload"))); });
  expect(result).toBe(false);
  expect(state.saving).toBe(false);
  expect(host.querySelector('[role="alert"]').textContent).toMatch(/could not be saved/);
  expect(host.textContent).not.toContain("private payload");
  expect(host.querySelector("textarea").value).toBe("Synthetic unsaved note");
  await act(async () => { result = await state.runSave(() => Promise.resolve()); });
  expect(result).toBe(true);
  expect(state.saveError).toBe("");
});

test("save and closure operations cannot overlap, including before a rerender", async () => {
  let resolve, first;
  const second = jest.fn();
  await act(async () => {
    first = state.runSave(() => new Promise(done => { resolve = done; }));
    expect(await state.runSave(second)).toBe(false);
  });
  expect(state.saving).toBe(true);
  expect(second).not.toHaveBeenCalled();
  await act(async () => { resolve(); expect(await first).toBe(true); });
  expect(state.saving).toBe(false);
  await act(async () => { expect(await state.runSave(second)).toBe(true); });
  expect(second).toHaveBeenCalledTimes(1);
});

test("expired-session rejection is not reported as a successful save", async () => {
  await act(async () => {
    expect(await state.runSave(() => Promise.reject({ response: { status: 401 } }))).toBe(false);
  });
  expect(state.saveError).toMatch(/session is locked/);
});
