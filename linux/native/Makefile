# Unprivileged child processes. No /dev/input devices or system services.
OUT ?= ../build/native
CC ?= cc
CFLAGS ?= -O2 -g0
CFLAGS += -std=c11 -Wall -Wextra -Wno-unused-parameter -D_GNU_SOURCE -I$(OUT)
PROTO := $(shell pkg-config --variable=pkgdatadir wayland-protocols)
PROTOCOLS := protocols/wlr-layer-shell-unstable-v1.xml \
             protocols/hyprland-global-shortcuts-v1.xml \
             $(PROTO)/stable/xdg-shell/xdg-shell.xml \
             $(PROTO)/unstable/keyboard-shortcuts-inhibit/keyboard-shortcuts-inhibit-unstable-v1.xml \
             $(PROTO)/unstable/relative-pointer/relative-pointer-unstable-v1.xml \
             $(PROTO)/unstable/pointer-constraints/pointer-constraints-unstable-v1.xml
SOURCES := $(addprefix $(OUT)/,$(notdir $(PROTOCOLS:.xml=.c)))
.PHONY: all wayland x11
all: x11 wayland
wayland: $(OUT)/inputbridge-wayland
x11: $(OUT)/inputbridge-x11

$(OUT):
	mkdir -p $@

define generate
$(OUT)/$(notdir $(1:.xml=.c)): $(1) | $(OUT)
	wayland-scanner private-code $$< $$@
$(OUT)/$(notdir $(1:.xml=.h)): $(1) | $(OUT)
	wayland-scanner client-header $$< $$@
endef
$(foreach protocol,$(PROTOCOLS),$(eval $(call generate,$(protocol))))

$(OUT)/inputbridge-wayland: wayland.c capture.h $(SOURCES) $(SOURCES:.c=.h) | $(OUT)
	$(CC) $(CFLAGS) wayland.c $(SOURCES) -o $@ $(shell pkg-config --cflags --libs wayland-client xkbcommon) -lm

$(OUT)/inputbridge-x11: x11.c capture.h | $(OUT)
	$(CC) $(CFLAGS) x11.c -o $@ $(shell pkg-config --cflags --libs x11 xkbcommon)
