const ID_RE = /^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$/;
const TASK_RE = /^task_[a-z0-9]{6,64}$/;
const DIGEST_RE = /^[0-9a-f]{64}$/;
const ERROR = "Operation failed";

function fail() {
  throw new Error(ERROR);
}

function isObject(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function isId(value) {
  return typeof value === "string" && ID_RE.test(value);
}

function validAttempt(value) {
  return Number.isSafeInteger(value) && value > 0;
}

function exactObject(value, keys) {
  if (!isObject(value)) return false;
  if (Object.keys(value).length !== keys.length) return false;
  for (let i = 0; i < keys.length; i += 1) {
    if (!Object.prototype.hasOwnProperty.call(value, keys[i])) return false;
  }
  return true;
}

function correlationFor(taskId, attempt) {
  if (!TASK_RE.test(taskId) || !validAttempt(attempt)) fail();
  const correlation = "factory-task:" + taskId + ":" + attempt;
  if (!isId(correlation)) fail();
  return correlation;
}

function makeRecord(owner, project, taskId, attempt, action, reference) {
  if (!isId(owner) || !isId(project) || !TASK_RE.test(taskId) || !validAttempt(attempt)) fail();
  if (action !== "execute" && action !== "cancel") fail();
  const correlation = correlationFor(taskId, attempt);
  const record = {
    v: 1,
    external_owner: owner,
    project,
    job: taskId,
    revision: attempt,
    correlation,
    action
  };
  if (action === "execute") {
    if (!isId(reference)) fail();
    record.reference = reference;
  }
  return Object.freeze(record);
}

function parseResponse(raw, action) {
  if (typeof raw !== "string" || raw.length < 2 || raw.length > 512) fail();
  if (raw.charCodeAt(raw.length - 1) !== 10) fail();
  const body = raw.slice(0, -1);
  const ok = /^\{"v":1,"status":"ok","digest":"([0-9a-f]{64})"\}$/.exec(body);
  if (ok) {
    if (action !== "execute") fail();
    return Object.freeze({ v: 1, status: "ok", digest: ok[1] });
  }
  const other = /^\{"v":1,"status":"(cancelled|denied|conflict|invalid|failed)"\}$/.exec(body);
  if (!other) fail();
  if (action === "execute" && other[1] === "cancelled") fail();
  return Object.freeze({ v: 1, status: other[1] });
}

export function factoryWorker({ stores, dispatchTask, owner, project, authorize, exchange } = {}) {
  if (!stores || typeof stores !== "object") fail();
  if (!stores.tasks || typeof stores.tasks.get !== "function" || typeof stores.tasks.transition !== "function") fail();
  if (!stores.work || typeof stores.work.completeWorkflow !== "function") fail();
  if (typeof dispatchTask !== "function" || typeof authorize !== "function" || typeof exchange !== "function") fail();
  if (!isId(owner) || !isId(project)) fail();

  function expectedExecution(taskId, attempt) {
    const sessionId = correlationFor(taskId, attempt);
    return { provider: owner, sessionId };
  }

  function exactExecution(value, expected) {
    return exactObject(value, ["provider", "sessionId"]) &&
      value.provider === owner &&
      value.sessionId === expected.sessionId;
  }

  function readReference(task) {
    if (!isObject(task.work)) fail();
    const workflow = task.work.workflow;
    const route = task.work.route;
    const input = task.work.input;
    if (!exactObject(workflow, ["id", "version"]) || workflow.id !== "bounded-edit" || workflow.version !== 1) fail();
    if (!exactObject(route, ["id", "version"]) || route.id !== "external-worker" || route.version !== 1) fail();
    if (!exactObject(input, ["reference"]) || !isId(input.reference)) fail();
    return input.reference;
  }

  function validateBase(task, taskId, attempt) {
    if (!isObject(task)) fail();
    if (task.id !== taskId || !TASK_RE.test(taskId)) fail();
    if (!Array.isArray(task.repositoryIds) || task.repositoryIds.length !== 1 || task.repositoryIds[0] !== project) fail();
    if (!validAttempt(task.attempt) || task.attempt !== attempt) fail();
    return readReference(task);
  }

  function verifyTask(task, taskId, attempt, state, reference, execution) {
    const currentReference = validateBase(task, taskId, attempt);
    if (currentReference !== reference) fail();
    if (task.state !== state) fail();
    if (state === "queued") {
      if (task.execution !== undefined && task.execution !== null) fail();
    } else if (!exactExecution(task.execution, execution)) {
      fail();
    }
    return currentReference;
  }

  function verifySucceeded(task, taskId, attempt, reference, execution, digest) {
    verifyTask(task, taskId, attempt, "succeeded", reference, execution);
    if (typeof digest !== "string" || !DIGEST_RE.test(digest)) fail();
    if (!isObject(task.workResult)) fail();
    if (!exactObject(task.workResult.output, ["digest"]) || task.workResult.output.digest !== digest) fail();
  }

  async function readTask(taskId) {
    const task = await stores.tasks.get(taskId);
    if (task === null || task === undefined) fail();
    return task;
  }

  async function run(taskId, attempt) {
    try {
      if (typeof taskId !== "string" || !TASK_RE.test(taskId) || !validAttempt(attempt)) fail();

      const initial = await readTask(taskId);
      const reference = validateBase(initial, taskId, attempt);
      verifyTask(initial, taskId, attempt, "queued", reference, null);

      const record = makeRecord(owner, project, taskId, attempt, "execute", reference);
      if ((await authorize(record)) !== true) fail();

      let current = await readTask(taskId);
      verifyTask(current, taskId, attempt, "queued", reference, null);

      const scopedTasks = Object.create(stores.tasks);
      scopedTasks.get = async (id) => {
        if (id !== taskId) fail();
        const canonical = await stores.tasks.get(id);
        verifyTask(canonical, taskId, attempt, "queued", reference, null);
        return canonical;
      };
      scopedTasks.transition = stores.tasks.transition.bind(stores.tasks);
      scopedTasks.recordExecution = stores.tasks.recordExecution.bind(stores.tasks);

      const scopedStores = Object.create(stores);
      scopedStores.tasks = scopedTasks;
      scopedStores.graphs = stores.graphs;

      const dispatched = await dispatchTask(scopedStores, {
        taskId,
        route: { id: "external-worker", version: 1 },
        launch: () => expectedExecution(taskId, attempt)
      });

      const execution = expectedExecution(taskId, attempt);
      verifyTask(dispatched, taskId, attempt, "running", reference, execution);

      current = await readTask(taskId);
      verifyTask(current, taskId, attempt, "running", reference, execution);

      if ((await authorize(record)) !== true) fail();

      current = await readTask(taskId);
      verifyTask(current, taskId, attempt, "running", reference, execution);

      const response = parseResponse(await exchange(record), "execute");

      current = await readTask(taskId);
      verifyTask(current, taskId, attempt, "running", reference, execution);

      if (response.status !== "ok") return response;

      if ((await authorize(record)) !== true) fail();

      current = await readTask(taskId);
      verifyTask(current, taskId, attempt, "running", reference, execution);

      const completed = await stores.work.completeWorkflow({
        task: { taskId, attempt },
        workflow: { id: "bounded-edit", version: 1 },
        output: { digest: response.digest }
      });

      verifySucceeded(completed, taskId, attempt, reference, execution, response.digest);

      const finalTask = await readTask(taskId);
      verifySucceeded(finalTask, taskId, attempt, reference, execution, response.digest);

      return response;
    } catch {
      throw new Error(ERROR);
    }
  }

  async function cancel(taskId, attempt) {
    try {
      if (typeof taskId !== "string" || !TASK_RE.test(taskId) || !validAttempt(attempt)) fail();

      const initial = await readTask(taskId);
      const reference = validateBase(initial, taskId, attempt);
      const execution = expectedExecution(taskId, attempt);
      if (initial.state !== "running" && initial.state !== "cancelled") fail();
      verifyTask(initial, taskId, attempt, initial.state, reference, execution);

      const record = makeRecord(owner, project, taskId, attempt, "cancel");

      if (initial.state === "running") {
        if ((await authorize(record)) !== true) fail();

        let current = await readTask(taskId);
        verifyTask(current, taskId, attempt, "running", reference, execution);

        await stores.tasks.transition(taskId, "cancelled", {
          expectFrom: "running",
          expectAttempt: attempt,
          expectExecution: execution,
          reason: "Operator cancelled"
        });

        current = await readTask(taskId);
        verifyTask(current, taskId, attempt, "cancelled", reference, execution);
      }

      if ((await authorize(record)) !== true) fail();

      let current = await readTask(taskId);
      verifyTask(current, taskId, attempt, "cancelled", reference, execution);

      const response = parseResponse(await exchange(record), "cancel");

      current = await readTask(taskId);
      verifyTask(current, taskId, attempt, "cancelled", reference, execution);

      return response;
    } catch {
      throw new Error(ERROR);
    }
  }

  return Object.freeze({ run, cancel });
}
