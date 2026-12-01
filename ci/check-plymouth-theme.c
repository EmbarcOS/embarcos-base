/* Exercise the real Plymouth script plugin without a display server or root.
 * Only the hardware renderer is substituted: parsing, PNG/text loading,
 * sprites, callbacks and compositing are the distribution's own Plymouth.
 */
#define _GNU_SOURCE
#define PLY_ENABLE_TRACING
#include <dlfcn.h>
#include <errno.h>
#include <limits.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#include <ply-boot-splash-plugin.h>
#include <ply-buffer.h>
#include <ply-event-loop.h>
#include <ply-key-file.h>
#include <ply-logger.h>
#include <ply-pixel-buffer.h>
#include <ply-pixel-display.h>
#include <ply-renderer.h>
#include <ply-utils.h>

static ply_pixel_buffer_t *canvas;
static const char *plugin_directory;
static unsigned width, height;
static size_t frame_size;
static unsigned flushes;

static void check(bool condition, const char *message)
{
    if (!condition) {
        fprintf(stderr, "Plymouth runtime check failed (%ux%u): %s\n", width, height, message);
        exit(EXIT_FAILURE);
    }
}

/* These symbols interpose on libply-splash-core's hardware operations. */
ply_pixel_buffer_t *ply_renderer_get_buffer_for_head(ply_renderer_t *renderer,
                                                     ply_renderer_head_t *head)
{
    (void) renderer;
    (void) head;
    return canvas;
}

void ply_renderer_flush_head(ply_renderer_t *renderer, ply_renderer_head_t *head)
{
    (void) renderer;
    (void) head;
    ++flushes;
}

/* Allow a rootless extraction of the same Debian packages as the image.
 * Label plugins otherwise use an absolute, compiled-in installation prefix.
 */
ply_module_handle_t *ply_open_module(const char *path)
{
    ply_module_handle_t *(*open_module)(const char *) = dlsym(RTLD_NEXT, "ply_open_module");
    check(open_module != NULL, "cannot resolve Plymouth module loader");
    const char *name = strrchr(path, '/');
    name = name ? name + 1 : path;
    if (plugin_directory && strncmp(name, "label-", 6) == 0) {
        char rebased[PATH_MAX];
        check(snprintf(rebased, sizeof rebased, "%s/%s", plugin_directory, name) < (int) sizeof rebased,
              "label plugin path is too long");
        return open_module(rebased);
    }
    return open_module(path);
}

static uint32_t *pixels(void)
{
    return ply_pixel_buffer_get_argb32_data(canvas);
}

static uint32_t rgb(unsigned x, unsigned y)
{
    return pixels()[(size_t) y * width + x] & 0xffffff;
}

static void paint(ply_event_loop_t *loop)
{
    /* The plugin refreshes at 50 Hz. Allow a complete scheduled refresh. */
    struct timespec delay = { .tv_sec = 0, .tv_nsec = 30000000 };
    while (nanosleep(&delay, &delay) == -1 && errno == EINTR) {}
    ply_event_loop_process_pending_events(loop);
    check(flushes > 0, "the real compositor did not flush the display");
}

static uint32_t *snapshot(void)
{
    uint32_t *copy = malloc(frame_size);
    check(copy != NULL, "cannot allocate frame snapshot");
    memcpy(copy, pixels(), frame_size);
    return copy;
}

static size_t differences(const uint32_t *reference, unsigned top, unsigned bottom)
{
    size_t different = 0;
    for (size_t i = (size_t) top * width; i < (size_t) bottom * width; ++i)
        different += reference[i] != pixels()[i];
    return different;
}

static void save_frame(const char *directory, const char *mode, const char *name)
{
    char path[PATH_MAX];
    check(snprintf(path, sizeof path, "%s/%ux%u-%s-%s.ppm", directory, width, height, mode, name)
              < (int) sizeof path, "preview path is too long");
    FILE *stream = fopen(path, "wb");
    check(stream != NULL, "cannot create preview frame");
    fprintf(stream, "P6\n%u %u\n255\n", width, height);
    for (size_t i = 0; i < (size_t) width * height; ++i) {
        uint32_t value = pixels()[i];
        unsigned char colour[] = { (value >> 16) & 255, (value >> 8) & 255, value & 255 };
        check(fwrite(colour, 1, sizeof colour, stream) == sizeof colour, "cannot write preview frame");
    }
    check(fclose(stream) == 0, "cannot close preview frame");
}

int main(int argc, char **argv)
{
    check(argc == 7, "usage: check-theme descriptor plugin-directory output-directory width height boot|shutdown");
    width = (unsigned) strtoul(argv[4], NULL, 10);
    height = (unsigned) strtoul(argv[5], NULL, 10);
    check(width >= 320 && width <= 4096 && height >= 320 && height <= 4096, "invalid display size");
    frame_size = (size_t) width * height * sizeof(uint32_t);
    plugin_directory = argv[2];
    const char *mode = argv[6];
    check(strcmp(mode, "boot") == 0 || strcmp(mode, "shutdown") == 0, "invalid splash mode");

    ply_logger_t *logger = ply_logger_get_error_default();
    ply_logger_set_output_fd(logger, STDERR_FILENO);
    ply_logger_set_flush_policy(logger, PLY_LOGGER_FLUSH_POLICY_EVERY_TIME);
    if (getenv("PLYMOUTH_TEST_TRACE"))
        ply_logger_toggle_tracing(logger);

    char module_path[PATH_MAX];
    check(snprintf(module_path, sizeof module_path, "%s/script.so", plugin_directory) < (int) sizeof module_path,
          "script plugin path is too long");
    void *module = dlopen(module_path, RTLD_NOW | RTLD_GLOBAL);
    if (!module)
        fprintf(stderr, "%s\n", dlerror());
    check(module != NULL, "cannot load the real script plugin");

    ply_boot_splash_plugin_interface_t *(*get_interface)(void) =
        dlsym(module, "ply_boot_splash_plugin_get_interface");
    check(get_interface != NULL, "script plugin has no interface");
    ply_boot_splash_plugin_interface_t *api = get_interface();
    ply_key_file_t *key_file = ply_key_file_new(argv[1]);
    check(ply_key_file_load(key_file), "cannot read the theme descriptor");

    /* The plugin historically returns success even after a parser failure.
     * Use its own exported parser as a strict check before executing it.
     */
    void *(*parse_file)(const char *) = dlsym(module, "script_parse_file");
    void (*free_operation)(void *) = dlsym(module, "script_parse_op_free");
    check(parse_file && free_operation, "script plugin does not export its parser");
    char *script_path = ply_key_file_get_value(key_file, "script", "ScriptFile");
    void *operation = parse_file(script_path);
    check(operation != NULL, "Plymouth rejected the theme script syntax");
    free_operation(operation);
    free(script_path);

    canvas = ply_pixel_buffer_new(width, height);
    ply_pixel_display_t *display = ply_pixel_display_new(NULL, NULL);
    ply_event_loop_t *loop = ply_event_loop_get_default();
    ply_buffer_t *boot_output = ply_buffer_new();
    ply_boot_splash_plugin_t *plugin = api->create_plugin(key_file);
    check(plugin != NULL, "cannot create the script plugin");
    api->add_pixel_display(plugin, display);
    check(api->show_splash_screen(plugin, loop, boot_output,
              strcmp(mode, "shutdown") == 0 ? PLY_BOOT_SPLASH_MODE_SHUTDOWN : PLY_BOOT_SPLASH_MODE_BOOT_UP),
          "Plymouth could not show the splash");
    api->on_boot_progress(plugin, 0, 0);
    paint(loop);

    size_t white = 0, orange = 0;
    for (size_t i = 0; i < (size_t) width * height; ++i) {
        uint32_t colour = pixels()[i];
        unsigned r = (colour >> 16) & 255, g = (colour >> 8) & 255, b = colour & 255;
        white += r > 210 && g > 210 && b > 210;
        orange += r > 220 && g > 60 && g < 200 && b < 90;
    }
    check(white > 300 && orange > 300, "the white/orange EmbarcOS artwork was not rendered");
    uint32_t *empty = snapshot();
    unsigned bar_width = width / 2 < 480 ? width / 2 : 480;
    unsigned bar_x = (width - bar_width) / 2;
    unsigned bar_y = (unsigned) (height * 0.9) + 1;
    check(rgb(bar_x + 1, bar_y) == 0x203748, "zero progress should show only the track");
    api->on_boot_progress(plugin, 10, 0.5);
    paint(loop);
    check(rgb(bar_x + bar_width / 4, bar_y) == 0xff8c0a, "half progress has no orange fill");
    check(rgb(bar_x + bar_width * 3 / 4, bar_y) == 0x203748, "half progress overfilled the track");
    save_frame(argv[3], mode, "progress-half");
    api->on_boot_progress(plugin, 20, 1);
    paint(loop);
    check(rgb(bar_x + bar_width - 2, bar_y) == 0xff8c0a, "full progress did not reach the end");
    uint32_t *full = snapshot();

    api->display_password(plugin, "Unlock the EmbarcOS data volume:", 0);
    paint(loop);
    check(differences(full, (unsigned) (height * 0.62), (unsigned) (height * 0.74)) > 20,
          "the password prompt is not visible (check the Plymouth label plugin)");
    check(rgb(bar_x + 1, bar_y) != 0xff8c0a, "progress remains visible during a password prompt");
    uint32_t *no_bullets = snapshot();
    api->display_password(plugin, "Unlock the EmbarcOS data volume:", 4);
    paint(loop);
    size_t four_bullets = differences(no_bullets, 0, height);
    check(four_bullets > 10, "typed password is not masked with visible bullets");
    save_frame(argv[3], mode, "password");
    api->display_password(plugin, "Unlock the EmbarcOS data volume:", 200);
    paint(loop);
    check(differences(no_bullets, 0, height) > four_bullets, "long passwords did not update the entry");
    for (unsigned y = 0; y < height; ++y)
        for (unsigned x = 0; x < width; ++x)
            if (no_bullets[(size_t) y * width + x] != pixels()[(size_t) y * width + x])
                check(x > width / 10 && x < width * 9 / 10 && y > height * 7 / 10 && y < height * 9 / 10,
                      "password bullets escaped the entry box");
    api->display_password(plugin, "Unlock the EmbarcOS data volume:", 2);
    paint(loop);
    check(differences(no_bullets, 0, height) < four_bullets, "backspace left stale password bullets");
    free(no_bullets);

    api->display_question(plugin, "Recovery device:", "");
    paint(loop);
    uint32_t *no_answer = snapshot();
    api->display_question(plugin, "Recovery device:", "/dev/disk/by-label/EmbarcOS");
    paint(loop);
    check(differences(no_answer, (unsigned) (height * 0.7), (unsigned) (height * 0.9)) > 20,
          "question input is not displayed");
    save_frame(argv[3], mode, "question");
    free(no_answer);
    api->display_normal(plugin);
    paint(loop);
    check(memcmp(full, pixels(), frame_size) == 0, "returning to normal left stale dialog pixels");
    api->on_boot_progress(plugin, 21, -0.2);
    paint(loop);
    check(memcmp(empty, pixels(), frame_size) == 0, "negative progress was not clamped to zero");
    api->on_boot_progress(plugin, 22, 1.5);
    paint(loop);
    check(memcmp(full, pixels(), frame_size) == 0, "progress above one was not clamped");

    const char *messages[] = {
        "Starting EmbarcOS", "Checking storage", "Loading network settings",
        "Starting marine services", "Configuring the display", "Preparing desktop", "Ready"
    };
    for (size_t i = 0; i < sizeof messages / sizeof messages[0]; ++i)
        api->display_message(plugin, messages[i]);
    paint(loop);
    check(differences(full, 0, height / 3) > 50, "status messages were not drawn");
    check(differences(full, height / 3, height) == 0, "status messages overlap the picture or progress");
    save_frame(argv[3], mode, "messages");
    for (size_t i = 0; i < sizeof messages / sizeof messages[0]; ++i)
        api->hide_message(plugin, messages[i]);
    paint(loop);
    check(memcmp(full, pixels(), frame_size) == 0, "hiding messages left stale text");
    save_frame(argv[3], mode, "normal");

    free(empty);
    free(full);
    api->hide_splash_screen(plugin, loop);
    api->remove_pixel_display(plugin, display);
    api->destroy_plugin(plugin);
    ply_pixel_display_free(display);
    ply_pixel_buffer_free(canvas);
    ply_buffer_free(boot_output);
    ply_key_file_free(key_file);
    dlclose(module);
    printf("PASS %ux%u %s: artwork, progress, password, question, messages and restoration\n", width, height, mode);
    return 0;
}
