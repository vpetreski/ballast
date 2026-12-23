import type { Page } from "@playwright/test";

/**
 * The browsers of the tests are newer than many phones. This takes away what Safari does not have on the iPhones people hold,
 * before the first line of our code runs, on the page and in its worker. In December 2026 the page stayed empty on iPhones
 * with Safari 26.2 while all tests were green, because one line needed Symbol.dispose.
 */
const TAKE_AWAY = `{
  const real = globalThis.Symbol;
  const old = function Symbol(name) { return real(name); };
  for (const key of Reflect.ownKeys(real))
    if (!["dispose", "asyncDispose", "prototype", "name", "length"].includes(key)) old[key] = real[key];
  old.prototype = real.prototype;
  globalThis.Symbol = old;
  for (const name of ["SuppressedError", "DisposableStack", "AsyncDisposableStack", "Iterator", "Temporal", "Float16Array"])
    delete globalThis[name];
  delete Promise.try;
  delete Promise.withResolvers;
  delete Object.groupBy;
  delete Map.groupBy;
  delete Array.fromAsync;
  delete Map.prototype.getOrInsert;
  delete Map.prototype.getOrInsertComputed;
  const iterator = Object.getPrototypeOf(Object.getPrototypeOf([][real.iterator]()));
  for (const name of ["map", "filter", "take", "drop", "flatMap", "reduce", "toArray", "forEach", "some", "every", "find"])
    delete iterator[name];
  for (const name of ["union", "intersection", "difference", "symmetricDifference", "isSubsetOf", "isSupersetOf", "isDisjointFrom"])
    delete Set.prototype[name];
}
`;

export const makeOld = (page: Page, more = "") =>
  page.route("**/assets/*.js", async (route) => {
    const response = await route.fetch();
    await route.fulfill({ response, body: TAKE_AWAY + more + (await response.text()) });
  });
