/* Native Hyprland shortcuts, plus a transient layer-shell input target.
 * The route never requests input for a device that stays on the laptop. */
#include "capture.h"
#include <linux/input-event-codes.h>
#include <math.h>
#include <sys/mman.h>
#include <wayland-client.h>
#include "hyprland-global-shortcuts-v1.h"
#include "keyboard-shortcuts-inhibit-unstable-v1.h"
#include "pointer-constraints-unstable-v1.h"
#include "relative-pointer-unstable-v1.h"
#include "wlr-layer-shell-unstable-v1.h"

static struct wl_display *display;
static struct wl_compositor *compositor;
static struct wl_shm *shm;
static struct wl_seat *seat;
static struct zwlr_layer_shell_v1 *layers;
static struct hyprland_global_shortcuts_manager_v1 *globals;
static struct zwp_keyboard_shortcuts_inhibit_manager_v1 *inhibitors;
static struct zwp_pointer_constraints_v1 *constraints;
static struct zwp_relative_pointer_manager_v1 *relatives;

struct screen {
    struct wl_output *output;
    struct wl_surface *surface;
    uint32_t name;
    int left, top, width, height;
};
static struct screen screens[32];
static unsigned screen_count;
static bool configured, has_keyboard, has_pointer, inhibited;
static struct screen *current;

static void check_ready(void) {
    if ((!keyboard || (has_keyboard && inhibited)) && (!mouse || has_pointer))
        ready();
}

static void global_down(void *data, struct hyprland_global_shortcut_v1 *s, uint32_t hi,
                        uint32_t lo, uint32_t nsec) {
    send_shortcut((uintptr_t)data, true);
}

static void global_up(void *data, struct hyprland_global_shortcut_v1 *s, uint32_t hi,
                      uint32_t lo, uint32_t nsec) {
    send_shortcut((uintptr_t)data, false);
}

static const struct hyprland_global_shortcut_v1_listener hotkey_events = {
    .pressed = global_down, .released = global_up
};

static struct xkb_context *context;
static struct xkb_keymap *map;
static struct xkb_state *state;
static uint32_t repeat_code;
static int rate, delay;

static void keymap(void *data, struct wl_keyboard *kb, uint32_t format, int fd, uint32_t size) {
    if (format != WL_KEYBOARD_KEYMAP_FORMAT_XKB_V1 || size < 2 || size > 16 * 1024 * 1024)
        fail("keymap");
    char *text = mmap(NULL, size, PROT_READ, MAP_PRIVATE, fd, 0);
    close(fd);
    if (text == MAP_FAILED || text[size - 1]) fail("keymap");
    repeat_at = 0;
    xkb_state_unref(state);
    xkb_keymap_unref(map);
    map = xkb_keymap_new_from_string(context, text, XKB_KEYMAP_FORMAT_TEXT_V1, 0);
    munmap(text, size);
    if (!map || !(state = xkb_state_new(map))) fail("keymap");
}

static void keyboard_enter(void *data, struct wl_keyboard *kb, uint32_t serial,
                           struct wl_surface *surface, struct wl_array *keys) {
    has_keyboard = true;
    check_ready();
}

static void keyboard_leave(void *data, struct wl_keyboard *kb, uint32_t serial,
                           struct wl_surface *surface) {
    fail("keyboard-focus");
}

static void modifiers(void *data, struct wl_keyboard *kb, uint32_t serial, uint32_t depressed,
                      uint32_t latched, uint32_t locked, uint32_t group) {
    if (!state) return;
    xkb_mod_index_t caps = xkb_keymap_mod_get_index(map, XKB_MOD_NAME_CAPS);
    if (caps < 32) locked &= ~(1u << caps);
    xkb_state_update_mask(state, depressed, latched, locked, 0, 0, group);
}

static void emit_key(uint32_t code, bool down) {
    if (!has_keyboard || !state) return;
    const xkb_keysym_t *base;
    xkb_layout_index_t group = xkb_state_key_get_layout(state, code);
    int count = xkb_keymap_key_get_syms_by_level(map, code, group, 0, &base);
    xkb_keysym_t sym = xkb_state_key_get_one_sym(state, code);
    send_key(code, down, count ? *base : sym, sym);
}

static void key(void *data, struct wl_keyboard *kb, uint32_t serial, uint32_t time,
                uint32_t key, uint32_t pressed) {
    uint32_t code = key + 8;
    emit_key(code, pressed);
    if (pressed && rate > 0 && map && xkb_keymap_key_repeats(map, code)) {
        repeat_code = code;
        repeat_at = now_ms() + delay;
    } else if (!pressed && code == repeat_code) {
        repeat_at = 0;
    }
}

static void repeat_info(void *data, struct wl_keyboard *kb, int32_t hz, int32_t ms) {
    rate = hz > 120 ? 120 : hz;
    delay = ms < 100 ? 100 : ms;
    repeat_at = 0;
}

static void repeat_key(void) {
    emit_key(repeat_code, true);
    repeat_at = now_ms() + 1000 / rate;
}

static const struct wl_keyboard_listener keyboard_events = {
    .keymap = keymap, .enter = keyboard_enter, .leave = keyboard_leave, .key = key,
    .modifiers = modifiers, .repeat_info = repeat_info
};

static void inhibit_active(void *d, struct zwp_keyboard_shortcuts_inhibitor_v1 *i) {
    inhibited = true;
    check_ready();
}
static void inhibit_inactive(void *d, struct zwp_keyboard_shortcuts_inhibitor_v1 *i) {
    fail("inhibit");
}
static const struct zwp_keyboard_shortcuts_inhibitor_v1_listener inhibit_events = {
    .active = inhibit_active, .inactive = inhibit_inactive
};

static bool locked;
static double cursor_x, cursor_y;

static void lock_active(void *data, struct zwp_locked_pointer_v1 *p) { locked = true; }
static void lock_inactive(void *data, struct zwp_locked_pointer_v1 *p) { locked = false; }
static const struct zwp_locked_pointer_v1_listener lock_events = {
    .locked = lock_active, .unlocked = lock_inactive
};

static void position(double x, double y) {
    if (!current) return;
    cursor_x = fmin(current->width - 1, fmax(0, x));
    cursor_y = fmin(current->height - 1, fmax(0, y));
    // Use compositor coordinates for a continuous pointer across outputs,
    // including screens placed to the left or above the primary one.
    int left = current->left, top = current->top;
    int right = left + current->width, bottom = top + current->height;
    for (unsigned i = 0; i < screen_count; ++i) {
        struct screen *s = &screens[i];
        if (!s->width || !s->height) return;
        if (s->left < left) left = s->left;
        if (s->top < top) top = s->top;
        if (s->left + s->width > right) right = s->left + s->width;
        if (s->top + s->height > bottom) bottom = s->top + s->height;
    }
    send_point(cursor_x + current->left - left, cursor_y + current->top - top, right - left, bottom - top);
}

static void relative_motion(void *data, struct zwp_relative_pointer_v1 *p, uint32_t hi,
                            uint32_t lo, wl_fixed_t x, wl_fixed_t y, wl_fixed_t raw_x, wl_fixed_t raw_y) {
    if (locked) position(cursor_x + wl_fixed_to_double(x), cursor_y + wl_fixed_to_double(y));
}
static const struct zwp_relative_pointer_v1_listener relative_events = {
    .relative_motion = relative_motion
};

static void pointer_enter(void *data, struct wl_pointer *p, uint32_t serial,
                          struct wl_surface *surface, wl_fixed_t x, wl_fixed_t y) {
    current = wl_surface_get_user_data(surface);
    wl_pointer_set_cursor(p, serial, NULL, 0, 0);
    has_pointer = true;
    check_ready();
    position(wl_fixed_to_double(x), wl_fixed_to_double(y));
}

static void pointer_leave(void *data, struct wl_pointer *p, uint32_t serial, struct wl_surface *s) {
    has_pointer = false;
    current = NULL;
}

static void motion(void *data, struct wl_pointer *p, uint32_t time, wl_fixed_t x, wl_fixed_t y) {
    if (!locked) position(wl_fixed_to_double(x), wl_fixed_to_double(y));
}

static void button(void *data, struct wl_pointer *p, uint32_t serial, uint32_t time,
                   uint32_t code, uint32_t down) {
    const char *name = NULL;
    switch (code) {
        case BTN_LEFT: name = "left"; break;
        case BTN_RIGHT: name = "right"; break;
        case BTN_MIDDLE: name = "middle"; break;
        case BTN_SIDE: case BTN_BACK: name = "back"; break;
        case BTN_EXTRA: case BTN_FORWARD: name = "forward"; break;
    }
    if (name) printf("button %s %u\n", name, down);
}

// A compositor can report axis, axis_discrete and axis_value120 together.
// Choose one representation per axis/frame and retain fractional touchpad ticks.
static struct scroll_axis {
    int v120, steps;
    double pixels, remainder;
} axes[2];

static void axis(void *data, struct wl_pointer *p, uint32_t t, uint32_t a, wl_fixed_t v) {
    if (a < 2) axes[a].pixels += wl_fixed_to_double(v);
}
static void discrete(void *data, struct wl_pointer *p, uint32_t a, int32_t v) {
    if (a < 2) axes[a].steps += v;
}
static void value120(void *data, struct wl_pointer *p, uint32_t a, int32_t v) {
    if (a < 2) axes[a].v120 += v;
}
static void axis_source(void *d, struct wl_pointer *p, uint32_t source) {}
static void axis_stop(void *d, struct wl_pointer *p, uint32_t time, uint32_t a) {}

static void frame(void *data, struct wl_pointer *p) {
    for (int i = 0; i < 2; ++i) {
        struct scroll_axis *a = &axes[i];
        double ticks = a->v120 ? a->v120 : a->steps ? a->steps * 120.0 : a->pixels * 8.0;
        ticks += a->remainder;
        int delta = (int)round(ticks);
        *a = (struct scroll_axis){.remainder = ticks - delta};
        if (delta) printf("wheel %d %d\n", i, i ? delta : -delta);
    }
    // A compositor can leave one output and enter another in the same frame.
    if (!has_pointer && !ready_by) fail("pointer-focus");
}

static const struct wl_pointer_listener pointer_events = {
    .enter = pointer_enter, .leave = pointer_leave, .motion = motion, .button = button,
    .axis = axis, .frame = frame, .axis_source = axis_source, .axis_stop = axis_stop,
    .axis_discrete = discrete, .axis_value120 = value120
};

static void configure_layer(void *data, struct zwlr_layer_surface_v1 *layer, uint32_t serial,
                            uint32_t width, uint32_t height) {
    struct screen *screen = data;
    zwlr_layer_surface_v1_ack_configure(layer, serial);
    if (width < 2 || height < 2 || width > 32768 || height > 32768 || width * height > 64000000)
        fail("screen");
    if (screen->width == (int)width && screen->height == (int)height) return;
    screen->width = width;
    screen->height = height;
    int bytes = width * height * 4;
    int fd = memfd_create("inputbridge-route", MFD_CLOEXEC);
    if (fd < 0 || ftruncate(fd, bytes) < 0) fail("screen");
    // Transparent except for a small, non-interactive top-edge status line.
    uint32_t *pixels = mmap(NULL, bytes, PROT_WRITE, MAP_SHARED, fd, 0);
    if (pixels == MAP_FAILED) fail("screen");
    for (unsigned y = 0; y < 3 && y < height; ++y)
        for (int x = (int)width / 2 - 56; x < (int)width / 2 + 56; ++x)
            if (x >= 0 && x < (int)width)
                pixels[y * width + x] = (keyboard && (!mouse || x < (int)width / 2)) ? 0xff438bff : 0xff1cceb0;
    munmap(pixels, bytes);
    struct wl_shm_pool *pool = wl_shm_create_pool(shm, fd, bytes);
    close(fd);
    struct wl_buffer *buf = wl_shm_pool_create_buffer(pool, 0, width, height, width * 4, WL_SHM_FORMAT_ARGB8888);
    wl_shm_pool_destroy(pool);
    wl_surface_attach(screen->surface, buf, 0, 0);
    wl_surface_damage(screen->surface, 0, 0, width, height);
    wl_surface_commit(screen->surface);
    wl_buffer_destroy(buf);
}

static void layer_closed(void *d, struct zwlr_layer_surface_v1 *ls) { fail("closed"); }
static const struct zwlr_layer_surface_v1_listener layer_events = {
    .configure = configure_layer, .closed = layer_closed
};

static void create_layer(struct screen *screen, struct wl_output *output, bool focus, struct wl_pointer *pointer) {
    struct wl_surface *surface = screen->surface = wl_compositor_create_surface(compositor);
    wl_surface_set_user_data(surface, screen);
    struct zwlr_layer_surface_v1 *layer = zwlr_layer_shell_v1_get_layer_surface(
        layers, surface, output, ZWLR_LAYER_SHELL_V1_LAYER_OVERLAY, "inputbridge-control");
    zwlr_layer_surface_v1_add_listener(layer, &layer_events, screen);
    zwlr_layer_surface_v1_set_anchor(layer, ZWLR_LAYER_SURFACE_V1_ANCHOR_TOP |
        ZWLR_LAYER_SURFACE_V1_ANCHOR_BOTTOM | ZWLR_LAYER_SURFACE_V1_ANCHOR_LEFT |
        ZWLR_LAYER_SURFACE_V1_ANCHOR_RIGHT);
    zwlr_layer_surface_v1_set_exclusive_zone(layer, -1);
    zwlr_layer_surface_v1_set_size(layer, 0, 0);
    if (focus) {
        zwlr_layer_surface_v1_set_keyboard_interactivity(
            layer, ZWLR_LAYER_SURFACE_V1_KEYBOARD_INTERACTIVITY_EXCLUSIVE);
        struct zwp_keyboard_shortcuts_inhibitor_v1 *inhibit =
            zwp_keyboard_shortcuts_inhibit_manager_v1_inhibit_shortcuts(inhibitors, surface, seat);
        zwp_keyboard_shortcuts_inhibitor_v1_add_listener(inhibit, &inhibit_events, NULL);
    }
    if (!pointer) {
        struct wl_region *empty = wl_compositor_create_region(compositor);
        wl_surface_set_input_region(surface, empty);
        wl_region_destroy(empty);
    } else if (constraints && relatives && screen_count == 1) {
        struct zwp_locked_pointer_v1 *lock = zwp_pointer_constraints_v1_lock_pointer(
            constraints, surface, pointer, NULL, ZWP_POINTER_CONSTRAINTS_V1_LIFETIME_PERSISTENT);
        zwp_locked_pointer_v1_add_listener(lock, &lock_events, NULL);
        struct zwp_relative_pointer_v1 *rel = zwp_relative_pointer_manager_v1_get_relative_pointer(relatives, pointer);
        zwp_relative_pointer_v1_add_listener(rel, &relative_events, NULL);
    }
    wl_surface_commit(surface);
}

static void output_geometry(void *data, struct wl_output *output, int32_t x, int32_t y,
                            int32_t width_mm, int32_t height_mm, int32_t subpixel,
                            const char *make, const char *model, int32_t transform) {
    struct screen *screen = data;
    if (x < -1000000 || y < -1000000 || x > 1000000 || y > 1000000) fail("screen");
    screen->left = x;
    screen->top = y;
}

static void output_mode(void *d, struct wl_output *o, uint32_t flags, int32_t w, int32_t h, int32_t hz) {}
static const struct wl_output_listener output_events = {
    .geometry = output_geometry, .mode = output_mode
};

static void registry_global(void *d, struct wl_registry *r, uint32_t name, const char *iface, uint32_t v) {
#define BIND(dest, type, min, max) \
    if (!strcmp(iface, #type) && v >= min && !dest) \
        dest = wl_registry_bind(r, name, &type##_interface, v < max ? v : max)
    if (shortcuts) {
        BIND(globals, hyprland_global_shortcuts_manager_v1, 1, 1);
        return;
    }
    BIND(compositor, wl_compositor, 1, 4);
    BIND(shm, wl_shm, 1, 1);
    BIND(seat, wl_seat, 5, 8);
    BIND(layers, zwlr_layer_shell_v1, 1, 4);
    BIND(inhibitors, zwp_keyboard_shortcuts_inhibit_manager_v1, 1, 1);
    BIND(relatives, zwp_relative_pointer_manager_v1, 1, 1);
    BIND(constraints, zwp_pointer_constraints_v1, 1, 1);
    if (!strcmp(iface, "wl_output")) {
        if (configured || screen_count >= sizeof(screens) / sizeof(*screens)) fail("display-change");
        struct screen *screen = &screens[screen_count++];
        screen->name = name;
        screen->output = wl_registry_bind(r, name, &wl_output_interface, 1);
        wl_output_add_listener(screen->output, &output_events, screen);
    }
#undef BIND
}

static void registry_remove(void *d, struct wl_registry *r, uint32_t name) {
    for (unsigned i = 0; i < screen_count; ++i)
        if (screens[i].name == name) fail("display-change");
}
static const struct wl_registry_listener registry_events = {
    .global = registry_global, .global_remove = registry_remove
};

static int open_backend(int argc, char **argv) {
    display = wl_display_connect(NULL);
    if (!display) return -1;
    struct wl_registry *registry = wl_display_get_registry(display);
    wl_registry_add_listener(registry, &registry_events, NULL);
    if (wl_display_roundtrip(display) < 0) return -1;
    if (shortcuts) {
        if (!globals) fail("shortcuts");
        for (int i = 3; i < argc; ++i) {
            char id[24];
            snprintf(id, sizeof(id), "key%d", i - 3);
            struct hyprland_global_shortcut_v1 *g = hyprland_global_shortcuts_manager_v1_register_shortcut(
                globals, id, argv[2], "InputBridge control", argv[i]);
            hyprland_global_shortcut_v1_add_listener(g, &hotkey_events, (void *)(uintptr_t)(i - 3));
        }
        if (wl_display_roundtrip(display) < 0) return -1;
        ready();
    } else {
        if (!compositor || !seat || !shm || !layers || !screen_count || (keyboard && !inhibitors))
            fail("protocols");
        configured = true;
        if (keyboard) {
            context = xkb_context_new(XKB_CONTEXT_NO_FLAGS);
            if (!context) fail("keymap");
            wl_keyboard_add_listener(wl_seat_get_keyboard(seat), &keyboard_events, NULL);
        }
        struct wl_pointer *pointer = mouse ? wl_seat_get_pointer(seat) : NULL;
        if (pointer) wl_pointer_add_listener(pointer, &pointer_events, NULL);
        if (mouse && screen_count > 1) {
            for (unsigned i = 0; i < screen_count; ++i)
                create_layer(&screens[i], screens[i].output, keyboard && i == 0, pointer);
        } else {
            create_layer(&screens[0], NULL, keyboard, pointer);
        }
        if (wl_display_flush(display) < 0) return -1;
    }
    return wl_display_get_fd(display);
}

static void dispatch_events(void) {
    if (wl_display_dispatch(display) < 0 || wl_display_flush(display) < 0) fail("display");
}
