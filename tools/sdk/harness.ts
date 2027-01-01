/**
 * Host opt-in control bridge for HarnessV2. Accepts exactly one bounded ASCII command per prompt:
 * `delegate REF`, `cancel ID REV KEY`, or `follow ID CURSOR`. Multiple pending prompts are refused
 * without dispatch. It does not run shell, tools, inference, credentials, or arbitrary text. The
 * injected dispatcher must be bound to the exact queue owner and project. Admission uses
 * `replay: 'never'`, so uncertain admissions are rejected and never retried. Results are bounded
 * printable ASCII. Raw prompts are not logged by this adapter.
 */
import type {
  HarnessV2,
  HarnessV2DriveContext,
  HarnessV2EffectContext,
  HarnessV2LogSubmissionEvent,
  HarnessV2Usage,
} from '@ai-sdk/harness';

export type DispatchOutcome =
  | { readonly ok: true; readonly result: string }
  | { readonly ok: false; readonly rejection: string };

export type TrustedDispatcher = {
  readonly queueOwner: string;
  readonly project: string;
  dispatch(
    commandText: string,
    invocationId: string,
    stopSignal: AbortSignal,
  ): Promise<DispatchOutcome>;
};

export type ControlHarnessOptions = {
  readonly queueOwner: string;
  readonly project: string;
  readonly dispatcher: TrustedDispatcher;
  /** Pinned host lifetime signal. Use one harness per independently cancelled request. */
  readonly signal?: AbortSignal;
};

const MAX_COMMAND = 256;
const TOKEN_RE = /^[A-Za-z0-9._:/@+=-]{1,96}$/;

function isPositiveSafeIntegerToken(token: string): boolean {
  return /^[1-9][0-9]*$/.test(token) && Number.isSafeInteger(Number(token));
}

function isCanonicalUnsignedSafeIntegerToken(token: string): boolean {
  return /^(0|[1-9][0-9]*)$/.test(token) && Number.isSafeInteger(Number(token));
}

function emptyUsage(): HarnessV2Usage {
  return {
    inputTokens: {
      total: undefined,
      noCache: undefined,
      cacheRead: undefined,
      cacheWrite: undefined,
    },
    outputTokens: {
      total: undefined,
      text: undefined,
      reasoning: undefined,
    },
  };
}

function sanitize(value: string, max = 512): string {
  let out = '';
  let pendingSpace = false;
  for (let i = 0; i < value.length && out.length < max; i++) {
    const code = value.charCodeAt(i);
    let ch: string;
    if (code >= 0x20 && code <= 0x7e) {
      ch = value[i]!;
    } else if (code === 0x09 || code === 0x0a || code === 0x0d) {
      ch = ' ';
    } else {
      ch = '?';
    }
    if (ch === ' ') {
      if (out.length === 0 || pendingSpace) continue;
      pendingSpace = true;
      out += ' ';
    } else {
      pendingSpace = false;
      out += ch;
    }
  }
  return out.trim();
}

function extractText(content: unknown): string | undefined {
  if (typeof content === 'string') return content;
  if (Array.isArray(content) && content.length === 1) {
    const part = content[0] as { type?: unknown; text?: unknown } | undefined;
    if (part?.type === 'text' && typeof part.text === 'string') return part.text;
  }
  return undefined;
}

function parseCommand(
  text: string,
): { readonly kind: 'delegate' | 'cancel' | 'follow'; readonly text: string } | undefined {
  if (text.length === 0 || text.length > MAX_COMMAND) return undefined;
  for (let i = 0; i < text.length; i++) {
    const code = text.charCodeAt(i);
    if (code < 0x20 || code > 0x7e) return undefined;
  }
  const parts = text.split(' ');
  for (const part of parts) {
    if (!TOKEN_RE.test(part)) return undefined;
  }
  if (parts.length === 2 && parts[0] === 'delegate') {
    return { kind: 'delegate', text };
  }
  if (parts.length === 4 && parts[0] === 'cancel') {
    if (!isPositiveSafeIntegerToken(parts[2]!)) return undefined;
    return { kind: 'cancel', text };
  }
  if (parts.length === 3 && parts[0] === 'follow') {
    if (!isCanonicalUnsignedSafeIntegerToken(parts[2]!)) return undefined;
    return { kind: 'follow', text };
  }
  return undefined;
}

function emitText(ctx: HarnessV2EffectContext, id: string, text: string): void {
  ctx.emit({ type: 'text-start', id });
  ctx.emit({ type: 'text-delta', id, delta: text });
  ctx.emit({ type: 'text-end', id });
}

async function finish(
  context: HarnessV2DriveContext,
  unified: 'stop' | 'error' | 'cancelled',
): Promise<void> {
  const usage = emptyUsage();
  const finishReason = { unified, raw: undefined } as const;
  await context.finishStep({ stepNumber: 0, finishReason, usage });
  await context.finishTurn(
    unified === 'error'
      ? { finishReason, totalUsage: usage, error: { message: 'control bridge error' } }
      : { finishReason, totalUsage: usage },
  );
}

async function rejectDelivery(
  context: HarnessV2DriveContext,
  key: string,
  ids: readonly string[],
  text: string,
  deliver: boolean,
) {
  const safe = sanitize(text, 240) || 'rejected';
  return context.effect({
    key,
    name: 'control.reject',
    replay: 'safe',
    input: { t: 'reject' },
    ...(deliver ? { deliveredSubmissionIds: ids } : {}),
    fn: async (eff) => {
      if (!context.stopAbortSignal.aborted) {
        emitText(eff, 'control-reject', safe);
      }
      return { ok: false, text: safe };
    },
  });
}

async function runBatch(
  sessionId: string,
  context: HarnessV2DriveContext,
  dispatcher: TrustedDispatcher,
  submissions: readonly HarnessV2LogSubmissionEvent[],
): Promise<void> {
  if (context.stopAbortSignal.aborted || context.yieldAbortSignal.aborted) return;
  const ids = submissions.map(s => s.id);
  if (ids.length === 0) return;
  const key = `control:${JSON.stringify(ids)}`;

  if (ids.length > 1) {
    const rejected = await rejectDelivery(
      context,
      key,
      ids,
      'rejected: multiple commands',
      true,
    );
    if (context.stopAbortSignal.aborted || context.yieldAbortSignal.aborted) return;
    if (rejected.type === 'result') await finish(context, 'stop');
    else if (rejected.type === 'interrupted' && rejected.retryable) return;
    else await finish(context, 'error');
    return;
  }

  const submission = submissions[0]!;
  const rawText =
    submission.data.type === 'prompt'
      ? extractText(submission.data.message.content)
      : undefined;
  const parsed = rawText === undefined ? undefined : parseCommand(rawText);

  if (parsed === undefined) {
    const rejected = await rejectDelivery(
      context,
      key,
      ids,
      'rejected: invalid command',
      true,
    );
    if (context.stopAbortSignal.aborted || context.yieldAbortSignal.aborted) return;
    if (rejected.type === 'result') await finish(context, 'stop');
    else if (rejected.type === 'interrupted' && rejected.retryable) return;
    else await finish(context, 'error');
    return;
  }

  const invocationId = JSON.stringify([sessionId, ids[0]]);
  const dispatched = await context.effect({
    key,
    name: 'control.dispatch',
    replay: 'never',
    input: { t: 'dispatch', k: parsed.kind },
    deliveredSubmissionIds: ids,
    fn: async eff => {
      if (
        eff.abortSignal.aborted ||
        context.stopAbortSignal.aborted ||
        context.yieldAbortSignal.aborted
      ) {
        const text = 'rejected: aborted';
        if (!context.stopAbortSignal.aborted) {
          emitText(eff, 'control-reject', text);
        }
        return { ok: false, text };
      }

      let outcome: DispatchOutcome;
      try {
        outcome = await dispatcher.dispatch(parsed.text, invocationId, eff.abortSignal);
      } catch {
        const text = 'admission uncertain';
        if (!context.stopAbortSignal.aborted) {
          emitText(eff, 'control-reject', text);
        }
        return { ok: false, text };
      }

      if (!outcome.ok) {
        const reason = sanitize(outcome.rejection, 200);
        const text = reason.length > 0 ? `rejected: ${reason}` : 'rejected by dispatcher';
        if (!context.stopAbortSignal.aborted) {
          emitText(eff, 'control-reject', text);
        }
        return { ok: false, text };
      }

      const result = sanitize(outcome.result, 512);
      if (result.length === 0) {
        const text = 'rejected: empty result';
        if (!context.stopAbortSignal.aborted) {
          emitText(eff, 'control-reject', text);
        }
        return { ok: false, text };
      }

      if (!context.stopAbortSignal.aborted) {
        emitText(eff, 'control-result', result);
      }
      return { ok: true, text: result };
    },
  });

  if (context.stopAbortSignal.aborted || context.yieldAbortSignal.aborted) return;

  if (dispatched.type === 'result') {
    await finish(context, 'stop');
    return;
  }

  const rejected = await rejectDelivery(
    context,
    `control-reject:${JSON.stringify(ids)}`,
    ids,
    'admission uncertain',
    false,
  );

  if (context.stopAbortSignal.aborted || context.yieldAbortSignal.aborted) return;

  if (rejected.type === 'result') await finish(context, 'stop');
  else if (rejected.type === 'interrupted' && rejected.retryable) return;
  else await finish(context, 'error');
}

export function createControlHarness(options: ControlHarnessOptions): HarnessV2 {
  if (!options.queueOwner || !options.project) {
    throw new Error('missing queue binding');
  }
  if (
    options.dispatcher.queueOwner !== options.queueOwner ||
    options.dispatcher.project !== options.project
  ) {
    throw new Error('dispatcher binding mismatch');
  }
  if (options.signal !== undefined && !(options.signal instanceof AbortSignal)) {
    throw new Error('invalid signal');
  }

  const pinnedOwner = options.queueOwner;
  const pinnedProject = options.project;
  const pinnedDispatcher = options.dispatcher;
  const pinnedDispatch = pinnedDispatcher.dispatch;
  const pinnedSignal = options.signal;

  const dispatcher: TrustedDispatcher = {
    queueOwner: pinnedOwner,
    project: pinnedProject,
    dispatch: async (commandText, invocationId, stopSignal) => {
      if (
        options.queueOwner !== pinnedOwner ||
        options.project !== pinnedProject ||
        pinnedDispatcher.queueOwner !== pinnedOwner ||
        pinnedDispatcher.project !== pinnedProject ||
        pinnedDispatcher.dispatch !== pinnedDispatch ||
        options.dispatcher !== pinnedDispatcher ||
        options.signal !== pinnedSignal
      ) {
        return { ok: false, rejection: 'binding changed' };
      }
      if (stopSignal.aborted || pinnedSignal?.aborted) {
        return { ok: false, rejection: 'aborted' };
      }
      const dispatchSignal = pinnedSignal
        ? AbortSignal.any([stopSignal, pinnedSignal])
        : stopSignal;
      if (dispatchSignal.aborted) {
        return { ok: false, rejection: 'aborted' };
      }
      return await pinnedDispatch.call(
        pinnedDispatcher,
        commandText,
        invocationId,
        dispatchSignal,
      );
    },
  };

  return {
    specificationVersion: 'harness-v2',
    harnessId: 'control-bridge',
    builtinTools: Object.freeze({}),
    capabilities: {
      vision: false,
      steering: false,
      structuredOutput: false,
      manualCompaction: false,
      browserRuntime: false,
      builtinToolFiltering: false,
      providerOptions: false,
    },
    drive: async ({ sessionId, context }) => {
      if (context.stopAbortSignal.aborted || context.yieldAbortSignal.aborted) return;

      const current = context.log.getCurrentTurn();
      if (current !== undefined) {
        const undelivered = context.log.getUndeliveredSubmissions();
        if (undelivered.some(s => s.data.type === 'cancel')) {
          await finish(context, 'cancelled');
          return;
        }
        if (current.submissions.length > 0) {
          await runBatch(sessionId, context, dispatcher, current.submissions);
        }
        return;
      }

      const pending = context.log
        .getUndeliveredSubmissions()
        .filter(s => s.data.type === 'prompt');
      if (pending.length === 0) return;
      await runBatch(sessionId, context, dispatcher, pending);
    },
  };
}
