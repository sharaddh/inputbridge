/* Each child owns either a few desktop shortcut registrations or one
 * acknowledged route. Closing its control pipe drops every grab, even on
 * parent death. No event data goes to files, argv, or the local desktop. */
#pragma once

#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <xkbcommon/xkbcommon.h>

static bool keyboard, mouse, shortcuts;
static int64_t ready_by;
static int64_t repeat_at;

static int64_t now_ms(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (int64_t)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

static void fail(const char *reason) {
    printf("error %s\n", reason);
    exit(1);
}

static void ready(void) {
    if (!ready_by) return;
    ready_by = 0;
    puts("ready");
}

// The key is identified by physical keycode for ownership, base keysym for
// shortcuts, and the active layout's Unicode value for text. Caps Lock is
// applied on the phone route separately from the desktop lock indicator.
static void send_key(unsigned code, bool down, xkb_keysym_t base, xkb_keysym_t symbol) {
    if (!keyboard) return;
    char name[80] = {0};
    if (xkb_keysym_get_name(base, name, sizeof(name)) <= 0)
        strcpy(name, "unknown");
    printf("key %u %d %s %u\n", code, down, name, down ? xkb_keysym_to_utf32(symbol) : 0);
}

static void send_shortcut(unsigned index, bool down) {
    printf("shortcut %u %d\n", index, down);
}

static void send_point(double x, double y, int width, int height) {
    if (mouse && width > 1 && height > 1)
        printf("point %.9f %.9f\n", x / (width - 1), y / (height - 1));
}

static int open_backend(int argc, char **argv);
static void dispatch_events(void);
static void repeat_key(void);

int main(int argc, char **argv) {
    if (argc == 2 && !strcmp(argv[1], "--check")) return 0;
    if (argc < 3 || isatty(STDIN_FILENO) || isatty(STDOUT_FILENO)) return 2;
    shortcuts = !strcmp(argv[1], "shortcuts");
    if (!shortcuts) {
        if (strcmp(argv[1], "route") || argc != 3) return 2;
        keyboard = !strcmp(argv[2], "both") || !strcmp(argv[2], "keyboard");
        mouse = !strcmp(argv[2], "both") || !strcmp(argv[2], "mouse");
        if (!keyboard && !mouse) return 2;
    }
    setvbuf(stdout, NULL, _IOLBF, 0);
    // A stalled receiver must never keep local devices locked.
    if (fcntl(STDOUT_FILENO, F_SETFL, O_NONBLOCK) < 0) return 1;
    ready_by = now_ms() + 1200;
    const int fd = open_backend(argc, argv);
    if (fd < 0) fail("unavailable");
    struct pollfd fds[] = {{STDIN_FILENO, POLLIN, 0}, {fd, POLLIN, 0}};
    int64_t deadline = now_ms() + 2000;
    for (;;) {
        if (ferror(stdout)) return 1;
        const int64_t now = now_ms();
        if (now >= deadline) fail("heartbeat");
        if (ready_by && now >= ready_by) fail("focus");
        if (repeat_at && now >= repeat_at) repeat_key();
        int64_t due = ready_by ? ready_by : deadline;
        if (repeat_at && repeat_at < due) due = repeat_at;
        int n = poll(fds, 2, due > now ? (int)(due - now) : 0);
        if (n < 0 && errno == EINTR) continue;
        if (n < 0) return 1;
        if (fds[0].revents) {
            char buf[64];
            if (read(STDIN_FILENO, buf, sizeof(buf)) <= 0) return 0;
            deadline = now_ms() + 2000;
        }
        if (fds[1].revents & (POLLERR | POLLHUP | POLLNVAL)) return 1;
        if (fds[1].revents & POLLIN) dispatch_events();
    }
}
