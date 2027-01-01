import type { Command, Sandbox } from "@vercel/sandbox" with { "resolution-mode": "import" };
import { Buffer } from "node:buffer";
import { createHash } from "node:crypto";
import { performance } from "node:perf_hooks";

export type SandboxAction = "start" | "write" | "wait" | "complete";

export interface SandboxClaim {
  readonly sandboxId: string;
  readonly sessionId: string;
  readonly version: string;
  readonly snapshot: string;
  readonly sha256: string;
  readonly length: number;
}

export interface SandboxHost {
  readonly sandbox: Sandbox;
  readonly sandboxId: string;
  readonly sessionId: string;
  readonly version: string;
  readonly denyNetwork: true;
  readonly authorizedSnapshot: string;
  authorize(
    action: SandboxAction,
    claim: SandboxClaim,
    signal: AbortSignal
  ): Promise<boolean>;
  retireById(
    sandboxId: string,
    sessionId: string,
    signal: AbortSignal
  ): Promise<boolean>;
  attestTeardown(
    sandboxId: string,
    sessionId: string,
    signal: AbortSignal
  ): Promise<boolean>;
  reconcileCosts(
    input: {
      sandboxId: string;
      sessionId: string;
      version: string;
      exitCode: number | null;
      stopped: boolean;
      teardownAttested: boolean;
    },
    signal: AbortSignal
  ): Promise<boolean>;
}

export interface HashOptions {
  signal?: AbortSignal;
  deadlineMs: number;
  maxOutputBytes?: number;
  stopTimeoutMs?: number;
}

export type HashResult =
  | {
      ok: true;
      sha256: string;
      exitCode: 0;
      bytesWritten: number;
      stdoutBytes: number;
      stderrBytes: number;
      sandboxId: string;
      sessionId: string;
      version: string;
      stopped: true;
      teardownAttested: true;
      costsReconciled: true;
    }
  | {
      ok: false;
      reason: string;
      uncertain: boolean;
      exitCode: number | null;
      sandboxId: string;
      sessionId: string;
      version: string;
      stopped: boolean;
      teardownAttested: boolean;
      costsReconciled: boolean;
    };

class SafeError extends Error {
  constructor(readonly reason: string) {
    super(reason);
  }
}

function abortReason(signal: AbortSignal): Error {
  const reason = signal.reason;
  return reason instanceof Error ? reason : new Error("aborted");
}

function raceSignal<T>(promise: Promise<T>, signal: AbortSignal): Promise<T> {
  if (signal.aborted) {
    promise.catch(() => {});
    return Promise.reject(abortReason(signal));
  }
  return new Promise<T>((resolve, reject) => {
    const onAbort = () => {
      signal.removeEventListener("abort", onAbort);
      reject(abortReason(signal));
    };
    signal.addEventListener("abort", onAbort, { once: true });
    promise.then(
      (value) => {
        signal.removeEventListener("abort", onAbort);
        resolve(value);
      },
      (error) => {
        signal.removeEventListener("abort", onAbort);
        reject(error);
      }
    );
  });
}

interface Deadline {
  readonly signal: AbortSignal;
  timedOut(): boolean;
  expired(): boolean;
  dispose(): void;
}

function makeDeadlineSignal(
  parent: AbortSignal | undefined,
  ms: number
): Deadline {
  const controller = new AbortController();
  const deadlineAt = performance.now() + ms;
  let timedOut = false;
  const onParentAbort = () => controller.abort(parent?.reason);

  if (parent) {
    if (parent.aborted) controller.abort(parent.reason);
    else parent.addEventListener("abort", onParentAbort, { once: true });
  }

  const timer = setTimeout(() => {
    timedOut = true;
    controller.abort(new Error("deadline exceeded"));
  }, ms);

  return {
    signal: controller.signal,
    timedOut: () => timedOut,
    expired: () => performance.now() >= deadlineAt,
    dispose: () => {
      clearTimeout(timer);
      parent?.removeEventListener("abort", onParentAbort);
    }
  };
}

interface Pinned {
  readonly sandbox: Sandbox;
  readonly claim: SandboxClaim;
}

function pinHost(
  host: SandboxHost,
  sha256: string,
  length: number
): Pinned {
  if (!host || !host.sandbox) throw new SafeError("missing sandbox");
  if (!host.sandboxId) throw new SafeError("missing sandbox id");
  if (!host.sessionId) throw new SafeError("missing session id");
  if (!host.version) throw new SafeError("missing version");
  if (!host.authorizedSnapshot) throw new SafeError("missing authorized snapshot");
  if (host.denyNetwork !== true) throw new SafeError("network must be denied");

  const sandbox = host.sandbox;
  if (sandbox.name !== host.sandboxId) throw new SafeError("sandbox id mismatch");
  if (sandbox.status !== "running") throw new SafeError("sandbox not running");
  if (sandbox.persistent !== false) {
    throw new SafeError("sandbox must be single-use");
  }
  if (sandbox.networkPolicy !== "deny-all") {
    throw new SafeError("network policy mismatch");
  }
  if (sandbox.sourceSnapshotId !== host.authorizedSnapshot) {
    throw new SafeError("snapshot mismatch");
  }
  if (sandbox.currentSession().sessionId !== host.sessionId) {
    throw new SafeError("session id mismatch");
  }

  return {
    sandbox,
    claim: Object.freeze({
      sandboxId: host.sandboxId,
      sessionId: host.sessionId,
      version: host.version,
      snapshot: host.authorizedSnapshot,
      sha256,
      length
    })
  };
}

function verifyPinnedImmutable(host: SandboxHost, pin: Pinned): void {
  const claim = pin.claim;
  if (host.sandbox !== pin.sandbox) throw new SafeError("sandbox replaced");
  if (host.sandboxId !== claim.sandboxId) {
    throw new SafeError("sandbox id changed");
  }
  if (host.sessionId !== claim.sessionId) {
    throw new SafeError("session id changed");
  }
  if (host.version !== claim.version) throw new SafeError("version changed");
  if (host.authorizedSnapshot !== claim.snapshot) {
    throw new SafeError("snapshot changed");
  }
  if (host.denyNetwork !== true) throw new SafeError("network must be denied");

  const sandbox = pin.sandbox;
  if (sandbox.name !== claim.sandboxId) {
    throw new SafeError("sandbox id mismatch");
  }
  if (sandbox.persistent !== false) {
    throw new SafeError("sandbox must be single-use");
  }
  if (sandbox.networkPolicy !== "deny-all") {
    throw new SafeError("network policy mismatch");
  }
  if (sandbox.sourceSnapshotId !== claim.snapshot) {
    throw new SafeError("snapshot mismatch");
  }
}

function verifyPin(host: SandboxHost, pin: Pinned): void {
  verifyPinnedImmutable(host, pin);
  const claim = pin.claim;
  const sandbox = pin.sandbox;
  if (sandbox.status !== "running") throw new SafeError("sandbox not running");
  if (sandbox.currentSession().sessionId !== claim.sessionId) {
    throw new SafeError("session id mismatch");
  }
}

async function authorize(
  host: SandboxHost,
  action: SandboxAction,
  claim: SandboxClaim,
  signal: AbortSignal
): Promise<boolean> {
  if (signal.aborted) throw new SafeError("aborted");
  const allowed = await raceSignal(
    host.authorize(action, claim, signal),
    signal
  );
  return allowed === true;
}

function ensureLive(deadline: Deadline): void {
  if (deadline.timedOut() || deadline.expired()) {
    throw new SafeError("deadline exceeded");
  }
  if (deadline.signal.aborted) throw new SafeError("aborted");
}

async function authorizeLive(
  host: SandboxHost,
  pin: Pinned,
  action: SandboxAction,
  deadline: Deadline
): Promise<void> {
  verifyPin(host, pin);
  ensureLive(deadline);
  const allowed = await authorize(host, action, pin.claim, deadline.signal);
  ensureLive(deadline);
  if (allowed !== true) throw new SafeError("authorization denied");
  verifyPin(host, pin);
}

// Idempotent post-teardown complete authorization. Do not test running status
// after successful teardown, but reject any replacement of the pinned claim.
async function finalAuthorizeAfterCleanup(
  host: SandboxHost,
  pin: Pinned,
  parent: AbortSignal | undefined,
  budgetMs: number
): Promise<boolean> {
  const deadline = makeDeadlineSignal(parent, budgetMs);
  try {
    verifyPinnedImmutable(host, pin);
    if (deadline.signal.aborted || deadline.expired()) return false;
    const allowed = await raceSignal(
      host.authorize("complete", pin.claim, deadline.signal),
      deadline.signal
    );
    if (deadline.signal.aborted || deadline.expired()) return false;
    if (allowed !== true) return false;
    verifyPinnedImmutable(host, pin);
    return true;
  } catch {
    return false;
  } finally {
    deadline.dispose();
  }
}

type LogCapture = {
  stdout: string;
  stdoutBytes: number;
};

async function consumeLogs(
  command: Command,
  deadline: Deadline,
  maxBytes: number
): Promise<LogCapture> {
  const signal = deadline.signal;
  const gen = command.logs({ signal });
  let stdout = "";
  const stdoutLimit = Math.min(maxBytes, 68);
  let stdoutBytes = 0;
  let closed = false;

  const close = () => {
    if (closed) return;
    closed = true;
    try {
      gen.close();
    } catch {
      // closing is best effort
    }
  };
  const onAbort = () => close();
  signal.addEventListener("abort", onAbort, { once: true });

  try {
    let records = 0;
    for await (const line of gen) {
      ensureLive(deadline);
      records += 1;
      if (records > 256) throw new SafeError("too many log records");
      if (line.stream !== "stdout") {
        throw new SafeError(
          line.stream === "stderr"
            ? "unexpected stderr"
            : "unexpected stream"
        );
      }
      const data: unknown = line.data;
      if (typeof data !== "string") {
        throw new SafeError("unexpected digest output");
      }
      const size = Buffer.byteLength(data, "utf8");
      if (size === 0) continue;
      stdoutBytes += size;
      if (stdoutBytes > stdoutLimit) {
        throw new SafeError("output limit exceeded");
      }
      stdout += data;
    }
  } finally {
    signal.removeEventListener("abort", onAbort);
    close();
  }

  if (signal.aborted) throw new SafeError("aborted");
  return {
    stdout,
    stdoutBytes
  };
}

async function boundedPhase<T>(
  totalDeadline: number,
  phasesLeft: number,
  fn: (signal: AbortSignal) => Promise<T>,
  fallback: T,
  abortFinally = false
): Promise<T> {
  const remaining = totalDeadline - performance.now();
  if (remaining <= 0) return fallback;

  const slice = Math.max(1, Math.floor(remaining / phasesLeft));
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), slice);

  try {
    return await raceSignal(fn(controller.signal), controller.signal);
  } catch {
    return fallback;
  } finally {
    clearTimeout(timer);
    if (abortFinally) controller.abort();
  }
}

type CleanupOutcome = {
  stopped: boolean;
  teardownAttested: boolean;
  costsReconciled: boolean;
};

async function runCleanup(
  host: SandboxHost,
  pin: Pinned,
  command: Command | null,
  killNeeded: boolean,
  exitCode: number | null,
  budgetMs: number
): Promise<CleanupOutcome> {
  const totalDeadline = performance.now() + budgetMs;
  const claim = pin.claim;

  const stopped = await boundedPhase(
    totalDeadline,
    3,
    async (signal) => {
      const retire = host
        .retireById(claim.sandboxId, claim.sessionId, signal)
        .then((value) => value === true, () => false);
      if (killNeeded && command) {
        try {
          void Promise.resolve(
            command.kill(undefined, { abortSignal: signal })
          ).catch(() => {});
        } catch {
          // kill is best effort
        }
      }
      return await retire;
    },
    false,
    killNeeded
  );

  const teardownAttested = await boundedPhase(
    totalDeadline,
    2,
    async (signal) => {
      const value = await host.attestTeardown(
        claim.sandboxId,
        claim.sessionId,
        signal
      );
      return value === true;
    },
    false
  );

  const costsReconciled = await boundedPhase(
    totalDeadline,
    1,
    async (signal) => {
      const value = await host.reconcileCosts(
        {
          sandboxId: claim.sandboxId,
          sessionId: claim.sessionId,
          version: claim.version,
          exitCode,
          stopped,
          teardownAttested
        },
        signal
      );
      return value === true;
    },
    false
  );

  return { stopped, teardownAttested, costsReconciled };
}

function workFailureReason(
  error: unknown,
  deadline: Deadline | null,
  signal: AbortSignal
): string {
  if (error instanceof SafeError) return error.reason;
  if (deadline?.timedOut() || deadline?.expired()) return "deadline exceeded";
  if (signal.aborted) return "aborted";
  return "operation failed";
}

export async function hashApprovedBytes(
  host: SandboxHost,
  payload: Uint8Array,
  expectedSha256: string,
  maxBytes: number,
  options: HashOptions
): Promise<HashResult> {
  const maxOutputBytes = options.maxOutputBytes ?? 128;
  const cleanupMs = options.stopTimeoutMs ?? 5000;
  const parent = options.signal;
  const workMs = options.deadlineMs;

  let exitCode: number | null = null;
  let failure: string | null = null;
  let completed: {
    sha256: string;
    exitCode: 0;
    bytesWritten: number;
    stdoutBytes: number;
    stderrBytes: number;
  } | null = null;
  let publishAllowed = false;
  let deadline: Deadline | null = null;
  let pin: Pinned | null = null;
  let claimed = false;
  let command: Command | null = null;
  let killNeeded = false;

  try {
    if (!Number.isSafeInteger(workMs) || workMs < 1 || workMs > 2147483647) {
      throw new SafeError("invalid deadline");
    }
    if (!Number.isSafeInteger(maxOutputBytes) || maxOutputBytes <= 0) {
      throw new SafeError("invalid output limit");
    }
    if (
      !Number.isSafeInteger(cleanupMs) ||
      cleanupMs < 1 ||
      cleanupMs > 2147483647
    ) {
      throw new SafeError("invalid cleanup timeout");
    }
    if (!Number.isSafeInteger(maxBytes) || maxBytes <= 0) {
      throw new SafeError("invalid byte limit");
    }
    if (!(payload instanceof Uint8Array)) {
      throw new SafeError("invalid payload");
    }
    if (payload.byteLength > maxBytes) {
      throw new SafeError("payload exceeds limit");
    }
    if (!/^[0-9a-f]{64}$/.test(expectedSha256)) {
      throw new SafeError("invalid expected digest");
    }

    const copy = new Uint8Array(payload.byteLength);
    copy.set(payload);

    const localDigest = createHash("sha256").update(copy).digest("hex");
    if (localDigest !== expectedSha256) {
      throw new SafeError("payload digest mismatch");
    }

    deadline = makeDeadlineSignal(parent, workMs);
    const work = deadline;
    const signal = work.signal;
    const startedAt = performance.now();

    const activePin = pinHost(host, expectedSha256, copy.byteLength);
    pin = activePin;

    verifyPin(host, activePin);
    ensureLive(work);

    let allowed: boolean;
    try {
      allowed = await authorize(host, "start", activePin.claim, signal);
    } catch (error) {
      // Ambiguous start response: the host may already have granted the claim.
      // The host owns exclusive, idempotent teardown by sandbox and session id.
      // retireById must be authoritative, and late callbacks must be ignored so
      // they never revive, replace, or operate on the retired sandbox.
      claimed = true;
      throw error;
    }
    if (allowed !== true) throw new SafeError("start denied");
    claimed = true;
    verifyPin(host, activePin);
    ensureLive(work);

    const remaining = Math.floor(
      workMs - (performance.now() - startedAt)
    );
    if (!Number.isSafeInteger(remaining) || remaining <= 0) {
      throw new SafeError("deadline exceeded");
    }

    const cmd = await raceSignal(
      activePin.sandbox.runCommand({
        cmd: "/usr/bin/sha256sum",
        args: [],
        detached: true,
        stdin: true,
        signal,
        timeoutMs: remaining
      }),
      signal
    );
    command = cmd;
    killNeeded = true;
    verifyPin(host, activePin);

    await authorizeLive(host, activePin, "write", work);
    ensureLive(work);
    await raceSignal(cmd.writeStdin(copy, { abortSignal: signal }), signal);
    verifyPin(host, activePin);

    await authorizeLive(host, activePin, "write", work);
    ensureLive(work);
    await raceSignal(cmd.closeStdin({ abortSignal: signal }), signal);
    verifyPin(host, activePin);

    await authorizeLive(host, activePin, "wait", work);
    ensureLive(work);
    const finished = await raceSignal(cmd.wait({ signal }), signal);
    exitCode = finished.exitCode;
    verifyPin(host, activePin);

    ensureLive(work);
    const logs = await raceSignal(
      consumeLogs(cmd, work, maxOutputBytes),
      signal
    );
    if (exitCode !== 0) {
      throw new SafeError("remote command failed");
    }

    const match = /^([0-9a-f]{64})  -\n$/.exec(logs.stdout);
    if (!match) throw new SafeError("unexpected digest output");
    if (match[1] !== expectedSha256) {
      throw new SafeError("remote digest mismatch");
    }

    completed = {
      sha256: match[1],
      exitCode: 0,
      bytesWritten: copy.byteLength,
      stdoutBytes: logs.stdoutBytes,
      stderrBytes: 0
    };
    killNeeded = false;

    await authorizeLive(host, activePin, "complete", work);
    publishAllowed = true;
  } catch (error) {
    const signal = deadline?.signal ?? new AbortController().signal;
    failure = workFailureReason(error, deadline, signal);
  } finally {
    deadline?.dispose();
  }

  let fin: CleanupOutcome;
  if (pin && claimed) {
    fin = await runCleanup(
      host,
      pin,
      command,
      killNeeded,
      exitCode,
      cleanupMs
    );
  } else {
    fin = { stopped: false, teardownAttested: false, costsReconciled: false };
  }

  const finalized = fin.stopped && fin.teardownAttested && fin.costsReconciled;
  const sandboxId =
    pin?.claim.sandboxId ??
    (typeof host?.sandboxId === "string" ? host.sandboxId : "");
  const sessionId =
    pin?.claim.sessionId ??
    (typeof host?.sessionId === "string" ? host.sessionId : "");
  const version =
    pin?.claim.version ??
    (typeof host?.version === "string" ? host.version : "");

  if (completed && publishAllowed && finalized && pin) {
    if (parent?.aborted) {
      failure = "aborted";
    } else {
      const finalAuthMs = Math.min(cleanupMs, 250);
      const finalAllowed = await finalAuthorizeAfterCleanup(
        host,
        pin,
        parent,
        finalAuthMs
      );
      if (finalAllowed === true && !parent?.aborted) {
        return {
          ok: true,
          ...completed,
          sandboxId,
          sessionId,
          version,
          stopped: true,
          teardownAttested: true,
          costsReconciled: true
        };
      }
      failure = parent?.aborted
        ? "aborted"
        : "final authorization failed";
    }
  }

  return {
    ok: false,
    reason: failure ?? "finalization failed",
    uncertain: claimed ? !finalized : false,
    exitCode,
    sandboxId,
    sessionId,
    version,
    stopped: fin.stopped,
    teardownAttested: fin.teardownAttested,
    costsReconciled: fin.costsReconciled
  };
}
