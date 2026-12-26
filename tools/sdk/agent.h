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
#endif
