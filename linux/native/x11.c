/* X11 passive grabs for just the configured shortcuts. A separate route
 * connection takes active grabs only after Android accepts the selected mode. */
#include "capture.h"
#include <X11/XKBlib.h>
#include <X11/keysym.h>

static Display *display;
static Window root;
static int width, height;
static struct shortcut {
    KeyCode code;
    unsigned mask;
} bindings[8];
static int count;
static unsigned held[256];
static unsigned trigger;
static bool grabbed_caps, saved_caps;

static int x_error(Display *d, XErrorEvent *event) {
    fail(event->error_code == BadAccess ? "conflict" : "display");
    return 0;
}

static void bind_keys(int argc, char **argv) {
    if (argc - 2 > (int)(sizeof(bindings) / sizeof(*bindings))) fail("bindings");
    unsigned num_lock = XkbKeysymToModifiers(display, XK_Num_Lock);
    unsigned locks[] = {0, LockMask, num_lock, LockMask | num_lock};
    for (int i = 2; i < argc; ++i) {
        const char *key = argv[i];
        unsigned mask = 0;
        while (*key >= '0' && *key <= '9' && mask <= 255)
            mask = mask * 10 + (*key++ - '0');
        if (key == argv[i] || mask > 255) fail("bindings");
        if (*key != ':' || !key[1]) fail("bindings");
        KeyCode code = XKeysymToKeycode(display, XStringToKeysym(key + 1));
        if (!code) fail("keymap");
        bindings[count++] = (struct shortcut){code, mask};
        for (unsigned j = 0; j < (num_lock ? 4u : 2u); ++j)
            XGrabKey(display, code, mask | locks[j], root, False, GrabModeAsync, GrabModeAsync);
    }
}

static void key_event(XKeyEvent *k) {
    bool down = k->type == KeyPress;
    unsigned code = k->keycode;
    if (code >= 256) return;
    KeySym base = XkbKeycodeToKeysym(display, code, XkbGroupForCoreState(k->state), 0);
    if (shortcuts) {
        if (!down) {
            // The OS retains the passive grab until the initiating key is
            // released. A route started on an earlier release would race it.
            if (code == trigger && held[code]) {
                send_shortcut(held[code] - 1, false);
                memset(held, 0, sizeof(held));
                trigger = 0;
            }
        } else {
            unsigned mods = k->state & (ShiftMask | ControlMask | Mod1Mask | Mod4Mask | Mod5Mask);
            for (int i = 0; i < count; ++i) {
                if (bindings[i].code != code || bindings[i].mask != mods || held[code]) continue;
                if (!trigger) trigger = code;
                held[code] = i + 1;
                send_shortcut(i, true);
                break;
            }
        }
    } else if (keyboard) {
        unsigned consumed;
        KeySym sym = NoSymbol;
        XkbLookupKeySym(display, code, k->state & ~LockMask, &consumed, &sym);
        send_key(code, down, base, sym);
    }
    if (base == XK_Caps_Lock) {
        if (down && !grabbed_caps) {
            saved_caps = k->state & LockMask;
            grabbed_caps = true;
        }
        if (grabbed_caps)
            XkbLockModifiers(display, XkbUseCoreKbd, LockMask, saved_caps ? LockMask : 0);
        if (!down) grabbed_caps = false;
    }
}

static void click(XButtonEvent *e) {
    bool down = e->type == ButtonPress;
    send_point(e->x_root, e->y_root, width, height);
    const char *name = NULL;
    switch (e->button) {
        case 1: name = "left"; break;
        case 2: name = "middle"; break;
        case 3: name = "right"; break;
        case 8: name = "back"; break;
        case 9: name = "forward"; break;
        case 4: case 5: case 6: case 7:
            if (down) printf("wheel %d %d\n", e->button >= 6,
                             (e->button == 4 || e->button == 7) ? 120 : -120);
            break;
    }
    if (name) printf("button %s %d\n", name, down);
}

static void dispatch_events(void) {
    while (XPending(display)) {
        XEvent e;
        XNextEvent(display, &e);
        switch (e.type) {
            case KeyPress: case KeyRelease: key_event(&e.xkey); break;
            case ButtonPress: case ButtonRelease: if (mouse) click(&e.xbutton); break;
            case MotionNotify:
                send_point(e.xmotion.x_root, e.xmotion.y_root, width, height);
                break;
            case ConfigureNotify:
                if (e.xconfigure.window == root) {
                    width = e.xconfigure.width;
                    height = e.xconfigure.height;
                }
                break;
            case MappingNotify: XRefreshKeyboardMapping(&e.xmapping); break;
        }
        if (ferror(stdout)) exit(1);
    }
    XFlush(display);
}

static int open_backend(int argc, char **argv) {
    display = XOpenDisplay(NULL);
    if (!display) return -1;
    XSetErrorHandler(x_error);
    root = DefaultRootWindow(display);
    Bool detectable;
    XkbSetDetectableAutoRepeat(display, True, &detectable);
    if (shortcuts) {
        bind_keys(argc, argv);
    } else {
        if (keyboard && XGrabKeyboard(display, root, False, GrabModeAsync, GrabModeAsync,
                                      CurrentTime) != GrabSuccess)
            fail("keyboard-grab");
        if (mouse) {
            XSelectInput(display, root, StructureNotifyMask);
            int screen = DefaultScreen(display);
            width = DisplayWidth(display, screen);
            height = DisplayHeight(display, screen);
            Pixmap blank = XCreateBitmapFromData(display, root, "\0", 1, 1);
            XColor black = {0};
            Cursor hidden = XCreatePixmapCursor(display, blank, blank, &black, &black, 0, 0);
            unsigned events = PointerMotionMask | ButtonPressMask | ButtonReleaseMask;
            if (XGrabPointer(display, root, False, events, GrabModeAsync, GrabModeAsync,
                             root, hidden, CurrentTime) != GrabSuccess)
                fail("pointer-grab");
            Window r, child;
            int x, y, win_x, win_y;
            unsigned mask;
            if (!XQueryPointer(display, root, &r, &child, &x, &y, &win_x, &win_y, &mask)) fail("screen");
            send_point(x, y, width, height);
        }
    }
    XSync(display, False);
    ready();
    dispatch_events();
    return ConnectionNumber(display);
}

static void repeat_key(void) { /* The X server generates repeat presses. */ }
