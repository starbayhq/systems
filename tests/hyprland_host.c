// A single headless surface for nested Hyprland. Aquamarine needs DMA-BUF
// and xdg-shell v6. Deck's Pixman Sway offers neither. The only client is
// the test compositor. No input or physical output devices are opened.
#define WLR_USE_UNSTABLE
#include <drm_fourcc.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include <wlr/backend/headless.h>
#include <wlr/render/wlr_renderer.h>
#include <wlr/types/wlr_xdg_shell.h>

enum { WIDTH = 1280, HEIGHT = 720 };
static struct wlr_xdg_toplevel *view;
static struct wl_event_source *timer;

static int frame(void *data) {
    if (view) {
        struct timespec now;
        clock_gettime(CLOCK_MONOTONIC, &now);
        wlr_surface_send_frame_done(view->base->surface, &now);
    }
    return wl_event_source_timer_update(timer, 16);
}

static void commit(struct wl_listener *listener, void *data) {
    if (view->base->initial_commit)
        wlr_xdg_toplevel_set_size(view, WIDTH, HEIGHT);
    struct wlr_texture *texture = wlr_surface_get_texture(view->base->surface);
    if (!texture) return;
    if (texture->width != WIDTH || texture->height != HEIGHT) exit(2);

    // Record contrast on every committed primary frame, including transitions.
    // Count text edges instead of saving images or assuming a theme color.
    static unsigned char pixels[HEIGHT][WIDTH][4];
    const struct wlr_texture_read_pixels_options options = {
        .format = DRM_FORMAT_ABGR8888, .data = pixels, .stride = sizeof(pixels[0])
    };
    if (!wlr_texture_read_pixels(texture, &options)) exit(3);
    int edges = 0;
    for (int y = 0; y < HEIGHT; y++)
        for (int x = 1; x < WIDTH; x++)
            edges += abs(pixels[y][x][1] - pixels[y][x - 1][1]) > 55;
    printf("%d\n", edges);
    fflush(stdout);
}

static void destroy(struct wl_listener *listener, void *data) {
    exit(0);
}

static void toplevel(struct wl_listener *listener, void *data) {
    if (view) exit(4);
    view = data;
    static struct wl_listener on_commit = {.notify = commit}, on_destroy = {.notify = destroy};
    wl_signal_add(&view->base->surface->events.commit, &on_commit);
    wl_signal_add(&view->events.destroy, &on_destroy);
}

int main(void) {
    struct wl_display *display = wl_display_create();
    struct wl_event_loop *loop = wl_display_get_event_loop(display);
    struct wlr_backend *backend = wlr_headless_backend_create(loop);
    struct wlr_renderer *renderer = wlr_renderer_autocreate(backend);
    if (!renderer || !wlr_renderer_init_wl_display(renderer, display)) return 1;
    wlr_compositor_create(display, 6, renderer);
    wlr_seat_create(display, "headless");
    struct wlr_xdg_shell *shell = wlr_xdg_shell_create(display, 6);
    struct wl_listener created = {.notify = toplevel};
    wl_signal_add(&shell->events.new_toplevel, &created);
    timer = wl_event_loop_add_timer(loop, frame, NULL);
    wl_event_source_timer_update(timer, 16);
    if (!wlr_backend_start(backend) || wl_display_add_socket(display, "wayland-parent") < 0) return 1;
    wl_display_run(display);
}
