import os
import subprocess
import sys

ROOT = os.getcwd()
script = r'''
const assert = require("assert");
const { Cache } = require("./cache");

function deferred() {
  let resolve, reject;
  const promise = new Promise((res, rej) => { resolve = res; reject = rej; });
  return { promise, resolve, reject };
}

(async () => {
  const first = deferred();
  const cache = new Cache(() => first.promise);
  const p1 = cache.get("key");
  const p2 = cache.get("key");
  assert.strictEqual(cache.calls, 1, "concurrent calls must share one loader call");
  first.resolve("value");
  const values = await Promise.all([p1, p2]);
  assert.deepStrictEqual(values, ["value", "value"]);
  assert.strictEqual(await cache.get("key"), "value");
  assert.strictEqual(cache.calls, 1);

  const failing = deferred();
  let attempt = 0;
  const retry = new Cache(() => {
    attempt += 1;
    if (attempt === 1) return failing.promise;
    return Promise.resolve("recovered");
  });
  const f1 = retry.get("x");
  const f2 = retry.get("x");
  assert.strictEqual(retry.calls, 1);
  failing.reject(new Error("boom"));
  const settled = await Promise.allSettled([f1, f2]);
  assert.strictEqual(settled[0].status, "rejected");
  assert.strictEqual(settled[1].status, "rejected");
  assert.strictEqual(await retry.get("x"), "recovered");
  assert.strictEqual(retry.calls, 2);
  console.log("ok");
})().catch((err) => {
  console.error(err);
  process.exit(1);
});
'''
proc = subprocess.run(["node", "-e", script], cwd=ROOT, capture_output=True, text=True)
if proc.returncode != 0:
    sys.exit("race checks failed:\n" + proc.stdout + proc.stderr)
print("ok")
