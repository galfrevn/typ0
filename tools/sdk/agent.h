#ifndef AGENT_SDK_H
#define AGENT_SDK_H

/* POSIX.1-2008. The caller owns input_fd and supplies the child's environment. */
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/wait.h>
#include <unistd.h>

typedef int (*agent_event_fn)(const char *json, size_t length, void *context);

/* Each borrowed line lives through one callback. Return nonzero to cancel. */
static inline int agent_ask(const char *binary, int input_fd, char *const flags[],
                            char *const envp[], agent_event_fn event, void *context) {
    if (!binary || binary[0] != '/' || !envp || !event || input_fd < 0) {
        errno = EINVAL;
        return -1;
    }
    if (fcntl(input_fd, F_GETFD) < 0) return -1;
    size_t count = 0;
    while (flags && flags[count]) ++count;
    char **argv = calloc(count + 5, sizeof(*argv));
    if (!argv) return -1;
    argv[0] = (char *)binary;
    argv[1] = (char *)"ask";
    argv[2] = (char *)"--json-stream";
    for (size_t i = 0; i < count; ++i) argv[3+i] = flags[i];
    argv[count+3] = (char *)"-";

    int out[2];
    if (pipe(out) < 0) {
        free(argv);
        return -1;
    }
    pid_t pid;
    posix_spawn_file_actions_t actions;
    int err = posix_spawn_file_actions_init(&actions);
    if (!err) {
        if (fcntl(out[0], F_SETFD, FD_CLOEXEC) < 0 || fcntl(out[1], F_SETFD, FD_CLOEXEC) < 0) err = errno;
        if (!err) err = posix_spawn_file_actions_addclose(&actions, out[0]);
        if (!err) err = posix_spawn_file_actions_adddup2(&actions, input_fd, STDIN_FILENO);
        if (!err && input_fd > 2) err = posix_spawn_file_actions_addclose(&actions, input_fd);
        if (!err) err = posix_spawn_file_actions_adddup2(&actions, out[1], STDOUT_FILENO);
        if (!err && out[1] != STDOUT_FILENO) err = posix_spawn_file_actions_addclose(&actions, out[1]);
        if (!err) err = posix_spawn(&pid, binary, &actions, NULL, argv, envp);
        posix_spawn_file_actions_destroy(&actions);
    }
    free(argv);
    close(out[1]);
    if (err) {
        close(out[0]);
        errno = err;
        return -1;
    }

    FILE *stream = fdopen(out[0], "r");
    if (stream) {
        char *line = NULL;
        size_t cap = 0;
        ssize_t n;
        while ((n = getline(&line, &cap, stream)) >= 0) {
            if (!n || line[n-1] != '\n') { err = EPROTO; break; }
            line[--n] = 0;
            if (event(line, (size_t)n, context)) { err = ECANCELED; break; }
        }
        if (!err && !feof(stream)) err = errno ? errno : EIO;
        free(line);
        fclose(stream);
    } else {
        err = errno;
        close(out[0]);
    }
    if (err) kill(pid, SIGKILL);
    int status;
    while (waitpid(pid, &status, 0) < 0) {
        if (errno != EINTR) return -1;
    }
    if (err) { errno = err; return -1; }
    return WIFEXITED(status) ? WEXITSTATUS(status) : 128 + WTERMSIG(status);
}

#include <stdint.h>

typedef int (*agent_control_transport_fn)(const char *request, size_t len, void *ctx);

#define AGENT_CONTROL_VERSION 1u
#define AGENT_CONTROL_MAX_ID 128u
#define AGENT_CONTROL_MAX_OBJECTIVE 8192u
#define AGENT_CONTROL_MAX_REVISION 9007199254740991ULL
#define AGENT_CONTROL_CANCEL_CAP 768u

/* Zero means the transport validated the exact receipt. No implicit retries. */
static inline int agent_control_id_ok(const char *s) {
    if (!s || !s[0]) return 0;
    for (size_t i = 0; s[i]; ++i) {
        unsigned char c = (unsigned char)s[i];
        if (i >= AGENT_CONTROL_MAX_ID) return 0;
        int alnum = (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9');
        if (i == 0) {
            if (!alnum) return 0;
        } else if (!(alnum || c == '.' || c == '_' || c == ':' || c == '-')) {
            return 0;
        }
    }
    return 1;
}

static inline int agent_control_addc(char *b, size_t cap, size_t *n, char c) {
    if (*n >= cap) return ENOSPC;
    b[(*n)++] = c;
    return 0;
}

static inline int agent_control_adds(char *b, size_t cap, size_t *n, const char *s) {
    if (*n >= cap) return ENOSPC;
    int k = snprintf(b + *n, cap - *n, "%s", s);
    if (k < 0) return EINVAL;
    if ((size_t)k >= cap - *n) return ENOSPC;
    *n += (size_t)k;
    return 0;
}

static inline int agent_control_addu64(char *b, size_t cap, size_t *n, uint64_t v) {
    if (*n >= cap) return ENOSPC;
    int k = snprintf(b + *n, cap - *n, "%llu", (unsigned long long)v);
    if (k < 0) return EINVAL;
    if ((size_t)k >= cap - *n) return ENOSPC;
    *n += (size_t)k;
    return 0;
}

static inline int agent_control_addid(char *b, size_t cap, size_t *n, const char *id) {
    int e = agent_control_addc(b, cap, n, '"');
    if (!e) e = agent_control_adds(b, cap, n, id);
    if (!e) e = agent_control_addc(b, cap, n, '"');
    return e;
}

static inline int agent_control_addobj(char *b, size_t cap, size_t *n, const char *s) {
    if (!s) return EINVAL;
    int e = agent_control_addc(b, cap, n, '"');
    if (e) return e;
    size_t len = 0;
    int nonspace = 0;
    for (const unsigned char *p = (const unsigned char *)s; *p; ++p) {
        unsigned char c = *p;
        if (len >= AGENT_CONTROL_MAX_OBJECTIVE) return EOVERFLOW;
        if (c < 0x20u || c > 0x7eu) return EINVAL;
        ++len;
        if (c != ' ') nonspace = 1;
        if (c == '"' || c == '\\') {
            e = agent_control_addc(b, cap, n, '\\');
            if (e) return e;
        }
        e = agent_control_addc(b, cap, n, (char)c);
        if (e) return e;
    }
    if (!len || !nonspace) return EINVAL;
    return agent_control_addc(b, cap, n, '"');
}

static inline int agent_control_finish(char *b, size_t cap, size_t *n,
        agent_control_transport_fn send, void *ctx) {
    int e = agent_control_addc(b, cap, n, '\n');
    if (e) { errno = e; return -1; }
    if (send(b, *n, ctx) != 0) { errno = EPROTO; return -1; }
    return 0;
}

static inline int agent_control_cancel(agent_control_transport_fn send, void *ctx,
        unsigned version, const char *project_id, const char *actor,
        const char *object_id, const char *idempotency_key,
        uint64_t expected_revision) {
    if (version != AGENT_CONTROL_VERSION || !send ||
        !agent_control_id_ok(project_id) || !agent_control_id_ok(actor) ||
        !agent_control_id_ok(object_id) || !agent_control_id_ok(idempotency_key)) {
        errno = EINVAL; return -1;
    }
    if (!expected_revision) { errno = EINVAL; return -1; }
    if (expected_revision > AGENT_CONTROL_MAX_REVISION) { errno = EOVERFLOW; return -1; }
    char b[AGENT_CONTROL_CANCEL_CAP];
    size_t n = 0;
    int e = agent_control_adds(b, sizeof b, &n, "{\"v\":1,\"project_id\":");
    if (!e) e = agent_control_addid(b, sizeof b, &n, project_id);
    if (!e) e = agent_control_adds(b, sizeof b, &n, ",\"actor\":");
    if (!e) e = agent_control_addid(b, sizeof b, &n, actor);
    if (!e) e = agent_control_adds(b, sizeof b, &n, ",\"action\":\"cancel\",\"object_id\":");
    if (!e) e = agent_control_addid(b, sizeof b, &n, object_id);
    if (!e) e = agent_control_adds(b, sizeof b, &n, ",\"idempotency_key\":");
    if (!e) e = agent_control_addid(b, sizeof b, &n, idempotency_key);
    if (!e) e = agent_control_adds(b, sizeof b, &n, ",\"expected_revision\":");
    if (!e) e = agent_control_addu64(b, sizeof b, &n, expected_revision);
    if (!e) e = agent_control_addc(b, sizeof b, &n, '}');
    if (e) { errno = e; return -1; }
    return agent_control_finish(b, sizeof b, &n, send, ctx);
}

static inline int agent_control_create(agent_control_transport_fn send, void *ctx,
        unsigned version, const char *project_id, const char *actor,
        const char *object_id, const char *idempotency_key, const char *objective,
        const char *selection, const char *origin_ref, char *scratch, size_t capacity) {
    if (version != AGENT_CONTROL_VERSION || !send || !scratch ||
        !agent_control_id_ok(project_id) || !agent_control_id_ok(actor) ||
        !agent_control_id_ok(object_id) || !agent_control_id_ok(idempotency_key) ||
        !agent_control_id_ok(selection) || !agent_control_id_ok(origin_ref) || !objective) {
        errno = EINVAL; return -1;
    }
    size_t n = 0;
    int e = agent_control_adds(scratch, capacity, &n, "{\"v\":1,\"project_id\":");
    if (!e) e = agent_control_addid(scratch, capacity, &n, project_id);
    if (!e) e = agent_control_adds(scratch, capacity, &n, ",\"actor\":");
    if (!e) e = agent_control_addid(scratch, capacity, &n, actor);
    if (!e) e = agent_control_adds(scratch, capacity, &n, ",\"action\":\"create\",\"expected_revision\":0,\"object_id\":");
    if (!e) e = agent_control_addid(scratch, capacity, &n, object_id);
    if (!e) e = agent_control_adds(scratch, capacity, &n, ",\"idempotency_key\":");
    if (!e) e = agent_control_addid(scratch, capacity, &n, idempotency_key);
    if (!e) e = agent_control_adds(scratch, capacity, &n, ",\"objective\":");
    if (!e) e = agent_control_addobj(scratch, capacity, &n, objective);
    if (!e) e = agent_control_adds(scratch, capacity, &n, ",\"selection\":");
    if (!e) e = agent_control_addid(scratch, capacity, &n, selection);
    if (!e) e = agent_control_adds(scratch, capacity, &n, ",\"origin_ref\":");
    if (!e) e = agent_control_addid(scratch, capacity, &n, origin_ref);
    if (!e) e = agent_control_addc(scratch, capacity, &n, '}');
    if (e) { errno = e; return -1; }
    return agent_control_finish(scratch, capacity, &n, send, ctx);
}
#endif
