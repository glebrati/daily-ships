/*
 * sil_main.c : REMS software in the loop simulator.
 *
 *   rems_sil [--duration S] [--realtime] [--seed N] [--profile nominal|faults]
 *            [--inject NAME@T[+D]]... [--flash FILE] [--lcd-dump DIR]
 *            [--can-log FILE]
 *
 * Runs the unmodified application (app_init, then app_step in a loop) on
 * the simulated HAL. The ICD byte stream goes to stdout (binary), host
 * commands are read from stdin without blocking. Diagnostics go to stderr.
 * Default: as fast as possible; --realtime paces simulated time to the
 * wall clock for the live dashboard. --duration 0 runs until killed.
 */
#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#include "app.h"
#include "sim.h"

static volatile sig_atomic_t g_stop;

static void on_signal(int s)
{
    (void)s;
    g_stop = 1;
}

static void usage(FILE *f)
{
    fprintf(f,
            "usage: rems_sil [--duration S] [--realtime] [--seed N]\n"
            "                [--profile nominal|faults] [--inject NAME@T[+D]]...\n"
            "                [--flash FILE] [--lcd-dump DIR] [--can-log FILE]\n"
            "  stdout: ICD frames (binary), stdin: host commands, stderr: log\n"
            "  --duration 0 runs until interrupted (default 60 s)\n"
            "  injections: %s\n",
            profile_inject_names());
}

static double wall_s(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec * 1e-9;
}

static void sleep_s(double s)
{
    if (s <= 0.0) {
        return;
    }
    struct timespec ts;
    ts.tv_sec = (time_t)s;
    ts.tv_nsec = (long)((s - (double)ts.tv_sec) * 1e9);
    while (nanosleep(&ts, &ts) != 0 && errno == EINTR && !g_stop) {
    }
}

int main(int argc, char **argv)
{
    double duration = 60.0;
    bool realtime = false;
    const char *lcd_dir = NULL;
    const char *injects[64];
    int n_inj = 0;
    sim_cfg_t cfg = {.seed = 1u, .profile = "nominal", .link = SIM_LINK_STDIO};

    for (int i = 1; i < argc; i++) {
        const char *a = argv[i];
        bool has_val = i + 1 < argc;
        if (strcmp(a, "--duration") == 0 && has_val) {
            duration = strtod(argv[++i], NULL);
        } else if (strcmp(a, "--realtime") == 0) {
            realtime = true;
        } else if (strcmp(a, "--seed") == 0 && has_val) {
            cfg.seed = (uint32_t)strtoul(argv[++i], NULL, 0);
        } else if (strcmp(a, "--profile") == 0 && has_val) {
            cfg.profile = argv[++i];
        } else if (strcmp(a, "--inject") == 0 && has_val) {
            if (n_inj < 64) {
                injects[n_inj++] = argv[++i];
            } else {
                i++;
            }
        } else if (strcmp(a, "--flash") == 0 && has_val) {
            cfg.flash_file = argv[++i];
        } else if (strcmp(a, "--lcd-dump") == 0 && has_val) {
            lcd_dir = argv[++i];
        } else if (strcmp(a, "--can-log") == 0 && has_val) {
            cfg.can_log = argv[++i];
        } else if (strcmp(a, "--help") == 0 || strcmp(a, "-h") == 0) {
            usage(stdout);
            return 0;
        } else {
            fprintf(stderr, "rems_sil: bad argument '%s'\n", a);
            usage(stderr);
            return 2;
        }
    }
    if (strcmp(cfg.profile, "nominal") != 0 && strcmp(cfg.profile, "faults") != 0) {
        fprintf(stderr, "rems_sil: unknown profile '%s'\n", cfg.profile);
        return 2;
    }
    if (sim_init(&cfg) != 0) {
        fprintf(stderr, "rems_sil: simulator init failed (flash or CAN log file?)\n");
        return 1;
    }
    for (int i = 0; i < n_inj; i++) {
        if (sim_inject(injects[i]) != 0) {
            fprintf(stderr, "rems_sil: bad injection '%s'\n", injects[i]);
            usage(stderr);
            sim_shutdown();
            return 2;
        }
    }
    signal(SIGINT, on_signal);
    signal(SIGTERM, on_signal);
#ifdef SIGPIPE
    signal(SIGPIPE, SIG_IGN);
#endif

    fprintf(stderr, "rems_sil: profile %s, seed %u, duration %g s%s\n", cfg.profile,
            (unsigned)cfg.seed, duration, realtime ? ", realtime" : "");
    double w0 = wall_s();
    app_init();
    double next_dump = 5.0;
    double next_pace = 0.0;
    int dumps = 0;
    uint64_t steps = 0;
    while (!g_stop && (duration <= 0.0 || sim_now_s() < duration)) {
        app_step();
        sim_step_done();
        steps++;
        double t = sim_now_s();
        if (lcd_dir && t >= next_dump) {
            char path[1024];
            snprintf(path, sizeof path, "%s/lcd_t%03d.ppm", lcd_dir, (int)(next_dump + 0.5));
            if (sim_lcd_dump_ppm(path) == 0) {
                dumps++;
            } else {
                fprintf(stderr, "rems_sil: cannot write %s\n", path);
            }
            next_dump += 5.0;
        }
        if (realtime && t >= next_pace) {
            sim_link_flush();
            double ahead = t - (wall_s() - w0);
            if (ahead > 0.002) {
                sleep_s(ahead);
            }
            next_pace = t + 0.005;
        }
    }
    sim_link_flush();
    double wall = wall_s() - w0;
    uint64_t gap_ms = sim_wdg_max_gap_ns() / 1000000u;
    fprintf(stderr,
            "rems_sil: %.3f s simulated in %.3f s wall, %llu steps, %llu link bytes, "
            "%u CAN frames, %d LCD dumps, max watchdog gap %llu ms, SPI errors %u\n",
            sim_now_s(), wall, (unsigned long long)steps,
            (unsigned long long)sim_link_bytes_out(), (unsigned)sim_can_frames(), dumps,
            (unsigned long long)gap_ms, (unsigned)sim_spi_errors());
    if (gap_ms > 250u) {
        fprintf(stderr, "rems_sil: WARNING watchdog would have fired (gap > 250 ms)\n");
    }
    sim_shutdown();
    return 0;
}
