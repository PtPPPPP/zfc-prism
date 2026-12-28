/* SPDX-License-Identifier: MIT
 * Non-destructive USB-C PTP hardware probe for Nikon Z fc (libgphoto2).
 * Never deletes files from camera and never sends undocumented vendor commands.
 */
#define _DEFAULT_SOURCE
#include <gphoto2/gphoto2.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

static double now_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec * 1000.0 + (double)ts.tv_nsec / 1e6;
}

static void print_widget_val(Camera *cam, GPContext *ctx, const char *name) {
    CameraWidget *root = NULL, *child = NULL;
    if (gp_camera_get_config(cam, &root, ctx) < GP_OK) return;
    if (gp_widget_get_child_by_name(root, name, &child) >= GP_OK) {
        CameraWidgetType type = GP_WIDGET_WINDOW;
        gp_widget_get_type(child, &type);
        if (type == GP_WIDGET_TEXT || type == GP_WIDGET_RADIO || type == GP_WIDGET_MENU) {
            const char *val = NULL;
            if (gp_widget_get_value(child, &val) >= GP_OK)
                printf("WIDGET %s=%s\n", name, val ? val : "");
        } else if (type == GP_WIDGET_TOGGLE) {
            int val = 0;
            if (gp_widget_get_value(child, &val) >= GP_OK)
                printf("WIDGET %s=%d\n", name, val);
        } else if (type == GP_WIDGET_RANGE) {
            float val = 0.0f;
            if (gp_widget_get_value(child, &val) >= GP_OK)
                printf("WIDGET %s=%.2f\n", name, val);
        }
    }
    gp_widget_free(root);
}

static int set_widget_toggle(Camera *cam, GPContext *ctx, const char *name, int val) {
    CameraWidget *root = NULL, *child = NULL;
    int rc = gp_camera_get_config(cam, &root, ctx);
    if (rc < GP_OK) return rc;
    rc = gp_widget_get_child_by_name(root, name, &child);
    if (rc >= GP_OK) {
        rc = gp_widget_set_value(child, &val);
        if (rc >= GP_OK) rc = gp_camera_set_config(cam, root, ctx);
    }
    gp_widget_free(root);
    return rc;
}

static int set_widget_radio(Camera *cam, GPContext *ctx, const char *name, const char *val) {
    CameraWidget *root = NULL, *child = NULL;
    int rc = gp_camera_get_config(cam, &root, ctx);
    if (rc < GP_OK) return rc;
    rc = gp_widget_get_child_by_name(root, name, &child);
    if (rc >= GP_OK) {
        rc = gp_widget_set_value(child, val);
        if (rc >= GP_OK) rc = gp_camera_set_config(cam, root, ctx);
    }
    gp_widget_free(root);
    return rc;
}

static int get_widget_radio(Camera *cam, GPContext *ctx, const char *name, char *buf, size_t n) {
    CameraWidget *root = NULL, *child = NULL;
    int rc = gp_camera_get_config(cam, &root, ctx);
    if (rc < GP_OK) return rc;
    rc = gp_widget_get_child_by_name(root, name, &child);
    if (rc >= GP_OK) {
        const char *val = NULL;
        rc = gp_widget_get_value(child, &val);
        if (rc >= GP_OK && val) snprintf(buf, n, "%s", val);
    }
    gp_widget_free(root);
    return rc;
}

static int save_bytes(const char *path, const char *data, unsigned long size) {
    if (!size) return GP_ERROR_IO_WRITE;
    FILE *fp = fopen(path, "wbx");
    if (!fp) return GP_ERROR_IO_WRITE;
    int ok = fwrite(data, 1, size, fp) == size;
    return fclose(fp) == 0 && ok ? GP_OK : GP_ERROR_IO_WRITE;
}

static int save_preview(Camera *cam, GPContext *ctx, const char *out_path, double *dt_ms, unsigned long *sz) {
    CameraFile *file = NULL;
    int rc = gp_file_new(&file);
    if (rc < GP_OK) return rc;
    double t0 = now_ms();
    rc = gp_camera_capture_preview(cam, file, ctx);
    *dt_ms = now_ms() - t0;
    if (rc >= GP_OK) {
        const char *data = NULL;
        unsigned long size = 0;
        rc = gp_file_get_data_and_size(file, &data, &size);
        if (rc >= GP_OK) {
            *sz = size;
            rc = save_bytes(out_path, data, size);
        }
    }
    gp_file_free(file);
    return rc;
}

static void check_root_visibility(Camera *cam, GPContext *ctx) {
    CameraList *list = NULL;
    gp_list_new(&list);
    int rc = gp_camera_folder_list_folders(cam, "/store_00010001", list, ctx);
    if (rc >= GP_OK) {
        int n = gp_list_count(list);
        int zfc = 0;
        printf("ROOT_FOLDERS count=%d", n);
        for (int i = 0; i < n; i++) {
            const char *name = NULL;
            gp_list_get_name(list, i, &name);
            if (name) {
                printf(" %s", name);
                if (strcmp(name, "ZFC") == 0) zfc = 1;
            }
        }
        printf("\nZFC_VISIBLE=%d\n", zfc);
    } else {
        printf("ROOT_FOLDERS err=%d\nZFC_VISIBLE=0\n", rc);
    }
    gp_list_free(list);
}

static int download_file(Camera *cam, GPContext *ctx, const char *folder, const char *name, const char *dst) {
    CameraFile *file = NULL;
    int rc = gp_file_new(&file);
    if (rc < GP_OK) return rc;
    rc = gp_camera_file_get(cam, folder, name, GP_FILE_TYPE_NORMAL, file, ctx);
    if (rc >= GP_OK) {
        const char *data = NULL;
        unsigned long size = 0;
        rc = gp_file_get_data_and_size(file, &data, &size);
        if (rc >= GP_OK) {
            rc = save_bytes(dst, data, size);
            if (rc >= GP_OK)
                printf("DOWNLOADED path=%s/%s bytes=%lu dst=%s\n", folder, name, size, dst);
        }
    }
    gp_file_free(file);
    return rc;
}

static int parse_int(const char *s, int lo, int hi) {
    long v = strtol(s, NULL, 10);
    if (v < lo) return lo;
    if (v > hi) return hi;
    return (int)v;
}

static void usage(const char *prog) {
    printf("Usage: %s [--out-dir DIR] [--lv-frames N] [--af-cycles N] [--af-hold-ms MS]\n"
           "          [--capture N] [--list-widgets] [--list-root]\n", prog);
}

int main(int argc, char **argv) {
    const char *out_dir = ".";
    int lv_frames = 20;
    int af_cycles = 5;
    int af_hold_ms = 400;
    int captures = 0;
    int list_widgets = 0;
    int list_root = 0;

    setvbuf(stdout, NULL, _IONBF, 0);
    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--help") == 0 || strcmp(argv[i], "-h") == 0) {
            usage(argv[0]);
            return 0;
        } else if (strcmp(argv[i], "--out-dir") == 0 && i + 1 < argc) {
            out_dir = argv[++i];
        } else if (strcmp(argv[i], "--lv-frames") == 0 && i + 1 < argc) {
            lv_frames = parse_int(argv[++i], 0, 200);
        } else if (strcmp(argv[i], "--af-cycles") == 0 && i + 1 < argc) {
            af_cycles = parse_int(argv[++i], 0, 50);
        } else if (strcmp(argv[i], "--af-hold-ms") == 0 && i + 1 < argc) {
            af_hold_ms = parse_int(argv[++i], 0, 5000);
        } else if (strcmp(argv[i], "--capture") == 0 && i + 1 < argc) {
            captures = parse_int(argv[++i], 0, 20);
        } else if (strcmp(argv[i], "--list-widgets") == 0) {
            list_widgets = 1;
        } else if (strcmp(argv[i], "--list-root") == 0) {
            list_root = 1;
        } else {
            fprintf(stderr, "Unknown option: %s\n", argv[i]);
            return 2;
        }
    }

    char pathbuf[512];
    char orig_target[128] = {0};
    GPContext *ctx = gp_context_new();
    Camera *cam = NULL;
    gp_camera_new(&cam);

    int rc = gp_camera_init(cam, ctx);
    if (rc < GP_OK) {
        fprintf(stderr, "ERROR init rc=%d (%s)\n", rc, gp_result_as_string(rc));
        gp_camera_unref(cam);
        gp_context_unref(ctx);
        return 1;
    }

    if (list_root) {
        check_root_visibility(cam, ctx);
    }

    if (list_widgets) {
        const char *widgets[] = {
            "batterylevel", "capturetarget", "liveviewsize", "viewfinder",
            "f-number", "shutterspeed", "iso", "focusmode", "d054",
            "5003", "capturemode", "autofocusdrive", NULL
        };
        for (int i = 0; widgets[i]; i++) {
            print_widget_val(cam, ctx, widgets[i]);
        }
    }
    get_widget_radio(cam, ctx, "capturetarget", orig_target, sizeof(orig_target));

    printf("SAMPLE_PLAN base=%d af=%d window=%dms\n", lv_frames, af_cycles, af_hold_ms);
    int lv_ok = 0;
    for (int i = 0; i < lv_frames; i++) {
        snprintf(pathbuf, sizeof(pathbuf), "%s/lv/base_%02d.jpg", out_dir, i);
        double dt = 0.0;
        unsigned long sz = 0;
        rc = save_preview(cam, ctx, pathbuf, &dt, &sz);
        if (rc >= GP_OK) {
            lv_ok++;
            printf("LV_BASE %02d ok dt=%.1fms bytes=%lu\n", i, dt, sz);
        } else {
            printf("LV_BASE %02d ERR rc=%d (%s) dt=%.1fms\n", i, rc, gp_result_as_string(rc), dt);
            break;
        }
    }

    if (af_cycles > 0 && (lv_frames == 0 || lv_ok > 0)) {
        for (int cyc = 0; cyc < af_cycles; cyc++) {
            double t0 = now_ms();
            int arc = set_widget_toggle(cam, ctx, "autofocusdrive", 1);
            double returned = now_ms();
            double adt = returned - t0;
            printf("AF_CYCLE %d drive rc=%d (%s) dt=%.1fms\n",
                   cyc, arc, gp_result_as_string(arc), adt);
            if (arc < GP_OK) continue;
            /* Sample as soon as the drive call returns, halfway through the
             * requested window and at its end. Do not add preview I/O time to
             * the schedule. The camera can block inside the drive call. */
            for (int f = 0; f < 3; f++) {
                snprintf(pathbuf, sizeof(pathbuf), "%s/lv/af%d_%d.jpg", out_dir, cyc, f);
                double wait_ms = returned + af_hold_ms * f / 2.0 - now_ms();
                if (wait_ms > 0) usleep((useconds_t)(wait_ms * 1000.0));
                double offset = now_ms() - returned;
                double dt = 0.0;
                unsigned long sz = 0;
                rc = save_preview(cam, ctx, pathbuf, &dt, &sz);
                if (rc >= GP_OK) {
                    printf("LV_AF %d_%d ok dt=%.1fms bytes=%lu offset=%.1fms\n", cyc, f, dt, sz, offset);
                } else {
                    printf("LV_AF %d_%d ERR rc=%d (%s) dt=%.1fms offset=%.1fms\n",
                           cyc, f, rc, gp_result_as_string(rc), dt, offset);
                }
            }
        }
    }

    if (captures > 0) {
        int changed = (orig_target[0] && strcmp(orig_target, "Memory card") != 0);
        if (changed) {
            int trc = set_widget_radio(cam, ctx, "capturetarget", "Memory card");
            printf("CAPTURE_TARGET set=Memory_card rc=%d\n", trc);
        }
        for (int i = 0; i < captures; i++) {
            if (i > 0) {
                int arc = set_widget_toggle(cam, ctx, "autofocusdrive", 1);
                printf("CAPTURE %d pre_af rc=%d\n", i + 1, arc);
                if (af_hold_ms > 0) usleep((useconds_t)af_hold_ms * 1000u);
            }
            CameraFilePath cap_path;
            memset(&cap_path, 0, sizeof(cap_path));
            double t0 = now_ms();
            rc = gp_camera_capture(cam, GP_CAPTURE_IMAGE, &cap_path, ctx);
            double dt = now_ms() - t0;
            printf("CAPTURE %d rc=%d (%s) dt=%.1fms path=%s/%s\n",
                   i + 1, rc, gp_result_as_string(rc), dt, cap_path.folder, cap_path.name);
            if (rc >= GP_OK) {
                snprintf(pathbuf, sizeof(pathbuf), "%s/captured/cap%d_%s", out_dir, i + 1, cap_path.name);
                int drc = download_file(cam, ctx, cap_path.folder, cap_path.name, pathbuf);
                if (drc < GP_OK) printf("DOWNLOAD %d ERR rc=%d\n", i + 1, drc);
            }
        }
        if (changed) {
            set_widget_radio(cam, ctx, "capturetarget", orig_target);
        }
    }

    set_widget_toggle(cam, ctx, "viewfinder", 0);
    gp_camera_exit(cam, ctx);
    gp_camera_unref(cam);
    gp_context_unref(ctx);
    return 0;
}
