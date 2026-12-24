/* Runs a built typ0 against a scripted gateway on this machine: one headless task and one interactive session.
   usage: cc -o build/smoke tools/ci/smoke.c && build/smoke build/typ0
   In C because a session needs a pseudo terminal, which Blood's standard library does not have. */
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <fcntl.h>
#include <limits.h>
#include <poll.h>
#include <pthread.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>
#ifdef __APPLE__
#include <util.h>
#else
#include <pty.h>
#endif

#define EVENT(delta, end) "data: {\"choices\":[{\"index\":0,\"delta\":" delta end "\n\n"
#define CALL(index, name, arguments) \
    EVENT("{\"tool_calls\":[{\"index\":" index ",\"id\":\"call_" index "\",\"type\":\"function\"," \
          "\"function\":{\"name\":\"" name "\",\"arguments\":\"" arguments "\"}}]}", "}]}")
#define FINISH(reason) EVENT("{}", ",\"finish_reason\":\"" reason "\"}],\"usage\":{\"prompt_tokens\":10,\"completion_tokens\":5}}") "data: [DONE]\n\n"
#define TOOL_RESULT "\"role\":\"tool\""

static const char MODELS[] = "{\"object\":\"list\",\"data\":[]}";
static const char CALLS[] = CALL("0", "write", "{\\\"path\\\":\\\"hello.txt\\\",\\\"content\\\":\\\"hello\\\\n\\\"}")
                            CALL("1", "bash", "{\\\"command\\\":\\\"echo from-the-shell\\\"}") FINISH("tool_calls");
static const char ANSWER[] = EVENT("{\"content\":\"**Smoke** test \"}", "}]}") EVENT("{\"content\":\"finished.\"}", "}]}") FINISH("stop");

static const char *models = MODELS, *first_reply = CALLS, *last_reply = ANSWER;
static int pause_ms; /* between the events of an answer */
static const char *binary;
static char root[] = "/tmp/typ0-smoke.XXXXXX";
static int port;
static char seen[1 << 20];         /* what the program wrote since the last check */
static char last_request[1 << 20]; /* written by the gateway before it answers */

static pid_t running;

static void clean_up(void) {
    char command[64];
    if (running > 0) kill(running, SIGKILL); /* one that hangs */
    snprintf(command, sizeof command, "rm -rf %s", root);
    if (system(command)) perror(command);
}

static void check(int ok, const char *what, const char *detail) {
    if (!ok) {
        fprintf(stderr, "FAIL: %s\n%s\n", what, detail);
        exit(1);
    }
    printf("ok: %s\n", what);
    fflush(stdout);
}

/* The model calls two tools, and answers once their results are back. */
static void reply(FILE *client, const char *body) {
    const char *kind = "application/json", *content = models;
    if (*body) {
        kind = "text/event-stream";
        content = strstr(body, TOOL_RESULT) ? last_reply : first_reply;
    }
    fprintf(client, "HTTP/1.1 200 OK\r\ncontent-type: %s\r\ncontent-length: %zu\r\n\r\n", kind, strlen(content));
    for (const char *next; *content; content = next) {
        const char *end = strstr(content, "\n\n");
        next = end ? end + 2 : content + strlen(content);
        fwrite(content, 1, (size_t)(next - content), client);
        if (pause_ms) fflush(client), usleep((useconds_t)pause_ms * 1000);
    }
    fflush(client);
}

static void *serve(void *arg) {
    FILE *in = fdopen((int)(long)arg, "r"), *out = fdopen(dup((int)(long)arg), "w");
    char line[4096], *body = calloc(1, sizeof last_request);
    size_t length = 0;
    while (fgets(line, sizeof line, in)) {
        if (!strncasecmp(line, "content-length:", 15)) length = strtoul(line + 15, NULL, 10);
        if (strcmp(line, "\r\n")) continue;
        if (length >= sizeof last_request || fread(body, 1, length, in) != length) break;
        body[length] = 0;
        if (length) strcpy(last_request, body);
        reply(out, body);
        length = 0;
    }
    fclose(in);
    fclose(out);
    free(body);
    return NULL;
}

static void *accept_clients(void *arg) {
    for (;;) {
        pthread_t thread;
        int client = accept((int)(long)arg, NULL, NULL);
        if (client >= 0 && !pthread_create(&thread, NULL, serve, (void *)(long)client)) pthread_detach(thread);
    }
}

static void start_gateway(void) {
    struct sockaddr_in address = {.sin_family = AF_INET, .sin_addr.s_addr = htonl(INADDR_LOOPBACK)};
    socklen_t size = sizeof address;
    pthread_t thread;
    int server = socket(AF_INET, SOCK_STREAM, 0);
    if (bind(server, (void *)&address, size) || listen(server, 16) || getsockname(server, (void *)&address, &size) ||
        pthread_create(&thread, NULL, accept_clients, (void *)(long)server)) {
        perror("gateway");
        exit(1);
    }
    port = ntohs(address.sin_port);
}

/* Starts typ0 in a new workspace; *fd is its terminal, or its standard output when it has none. */
static pid_t start(const char *name, char *const argv[], int terminal, int *fd) {
    char home[128], work[128], home_var[160], pwd_var[160], url_var[96];
    int out[2];
    struct winsize size = {.ws_row = 30, .ws_col = 100};
    snprintf(home, sizeof home, "%s/%s-home", root, name);
    snprintf(work, sizeof work, "%s/%s", root, name);
    snprintf(home_var, sizeof home_var, "HOME=%s", home);
    snprintf(pwd_var, sizeof pwd_var, "PWD=%s", work);
    snprintf(url_var, sizeof url_var, "TYP0_BASE_URL=http://127.0.0.1:%d/v1", port);
    char *env[] = {home_var, pwd_var, url_var, "PATH=/usr/bin:/bin", "SHELL=/bin/sh", "TERM=xterm-256color", "LANG=C.UTF-8", "AI_GATEWAY_API_KEY=smoke",
                   NULL};
    if (mkdir(home, 0700) || mkdir(work, 0700) || pipe(out)) return -1;
    pid_t pid = terminal ? forkpty(fd, NULL, NULL, &size) : fork();
    if (pid == 0) {
        if (!terminal) {
            dup2(open("/dev/null", O_RDONLY), 0);
            dup2(out[1], 1);
        }
        close(out[0]);
        close(out[1]);
        signal(SIGPIPE, SIG_DFL);
        if (!chdir(work)) execve(binary, argv, env);
        _exit(127);
    }
    close(out[1]);
    if (terminal) close(out[0]); else *fd = out[0];
    return running = pid;
}

/* Reads until the text shows, the program closes its side or the time is over. */
static int shows(int fd, const char *text, int seconds) {
    size_t length = 0;
    time_t end = time(NULL) + seconds;
    seen[0] = 0;
    while (!strstr(seen, text) && time(NULL) <= end && length < sizeof seen - 1) {
        struct pollfd ready = {.fd = fd, .events = POLLIN};
        if (poll(&ready, 1, 100) <= 0) continue;
        ssize_t n = read(fd, seen + length, sizeof seen - 1 - length);
        if (n <= 0) break;
        for (ssize_t i = 0; i < n; i++) if (!seen[length + i]) seen[length + i] = ' ';
        seen[length += n] = 0;
    }
    return strstr(seen, text) != NULL;
}

static int leaves_with_zero(pid_t pid, int fd) {
    int status = -1;
    shows(fd, "\1 never", 5); /* until it closes its side */
    for (int tries = 0; tries < 100 && !waitpid(pid, &status, WNOHANG); tries++) usleep(50000);
    if (status == -1) kill(pid, SIGKILL);
    running = 0;
    return status == 0;
}

static void headless(void) {
    int fd;
    char path[128], text[16] = "";
    char *const argv[] = {(char *)binary, "ask", "--mode", "full", "say hello", NULL};
    pid_t pid = start("headless", argv, 0, &fd);
    check(shows(fd, "finished.", 60) && leaves_with_zero(pid, fd), "the headless task answers", seen);
    snprintf(path, sizeof path, "%s/headless/hello.txt", root);
    check(read(open(path, O_RDONLY), text, sizeof text - 1) == 6 && !strcmp(text, "hello\n"), "the write tool wrote the file", text);
    const char *first = strstr(last_request, TOOL_RESULT), *second = first ? strstr(first + 1, TOOL_RESULT) : NULL;
    check(second && strstr(second, "from-the-shell") && !strstr(second + 1, TOOL_RESULT), "both tool results went back in order", last_request);
}

static void interactive(void) {
    int fd;
    char *const argv[] = {(char *)binary, NULL};
    pid_t pid = start("interactive", argv, 1, &fd);
    check(shows(fd, "/help", 20), "the first frame shows", seen);
    write(fd, "/mode full\r", 11);
    usleep(500000);
    write(fd, "say hello\r", 10);
    check(shows(fd, "finished.", 20), "the interactive reply shows", seen);
    usleep(500000);
    write(fd, "\4", 1);
    check(leaves_with_zero(pid, fd), "ctrl+d leaves with code 0", seen);
}

int main(int argc, char **argv) {
    if (argc != 2 || !(binary = realpath(argv[1], NULL)) || !mkdtemp(root)) {
        fprintf(stderr, "usage: smoke PATH_TO_TYP0\n");
        return 2;
    }
    atexit(clean_up);
    signal(SIGPIPE, SIG_IGN); /* a client may leave before its answer */
    start_gateway();
    headless();
    interactive();
}
