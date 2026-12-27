# Third-Party Notices & License Attribution

This repository contains original code under [GNU GPL v3](LICENSE) and files ported/adapted from upstream open-source and community-licensed projects for Nikon EXPEED 6 cameras. Each ported file preserves its original SPDX identifier and copyright notice.

## Upstream License Texts
- [`licenses/Z30-MIT.txt`](licenses/Z30-MIT.txt) — MIT License, Copyright (c) 2026 Wonder Lantern Z30 contributors. See the per-file exceptions below.
- [`licenses/Wonder-Lantern.txt`](licenses/Wonder-Lantern.txt) — Wonder Lantern Community License (`LicenseRef-Wonder-Lantern-Community`): free to use, study, modify, and redistribute free of charge; public derivatives must provide source under the same license; copyright notices must be preserved.
- [`licenses/Z5-Extensions-MIT.txt`](licenses/Z5-Extensions-MIT.txt) — MIT License (`wonder-lantern-z5`, Copyright (c) 2026 Z5 Extensions contributors).
- [`licenses/Z30-Direct-ISP-Tool-MIT.txt`](licenses/Z30-Direct-ISP-Tool-MIT.txt) — MIT License (`Miku-Z/z30-direct-isp-tool`, Copyright (c) 2026 Mikuder).

## Ported / Adapted Files (`WonderLantern/wonder-lantern-z30`, commit `697a78a`)

| Local Path | Upstream Source | License / SPDX |
| --- | --- | --- |
| `src/media/b3_skin.h`, `src/media/batch3.c`, Batch 3 strip integration in `m10.h` and `photo_fx.h` | `modules/skin_soften/skin_soften.c` and `features/photo/skin_soften*.py`. F5 luma, ellipse, block filter and gradient gate adapted to private M16 rows. Copyright (c) 2026 Wonder Lantern Z30 contributors | [LicenseRef-Wonder-Lantern-Community](licenses/Wonder-Lantern.txt) |
| `src/media/b3_focus.h` | `modules/focus_lock/focus_lock.c` and `features/photo/focus_lock_payload.py`. Per-lens limits and distance display adapted to a simulated calibrated lens. Copyright (c) 2026 Wonder Lantern Z30 contributors | [MIT](licenses/Z30-MIT.txt) |
| `src/zfc_prism/loader/batch3.py`, `src/media/batch3.c` and Batch 3 menu changes | `features/tracking3d/{tracking,ui}.py`, `features/photo/{focus_lock,focus_lock_ui,skin_soften_ui}.py` and `features/liveview/starlight.py`. Local search, menu and timing wrapper ported to C 1.81. Copyright (c) 2026 Wonder Lantern Z30 contributors | [LicenseRef-Wonder-Lantern-Community](licenses/Wonder-Lantern.txt) |
| `src/media/precapture.c`, `src/media/precapture.h` | `research/precapture/jpeg_queue.c`, state indication adapted from `features/research/precapture_osd.py`. C 1.81 JPEG-only replay, offline burst controller and LCD integration. Copyright (c) 2026 Wonder Lantern Z30 contributors | [LicenseRef-Wonder-Lantern-Community](licenses/Wonder-Lantern.txt) |
| `src/zfc_prism/loader/sdk_entry_copy.py`, `src/zfc_prism/loader/xmp_crop.py` | `features/research/sdk_entry_copy.py`, `tests/test_sdk_entry_copy.py` [MIT](licenses/Z30-MIT.txt) control-flow walk and `features/aspect/xmp_crop.py`. Copyright (c) 2026 Wonder Lantern Z30 contributors | [LicenseRef-Wonder-Lantern-Community](licenses/Wonder-Lantern.txt) |
| `src/zfc_prism/loader/precapture.py`, `tests/test_m17_precapture.py`, `tools/m17_sim.py` | `features/research/precapture.py`, `precapture_capture.py`, `precapture_ui.py`, `tests/test_precapture_queue.py`. Relocated hooks, mode selection, native pool and SDK event replay. Copyright (c) 2026 Wonder Lantern Z30 contributors | [MIT](licenses/Z30-MIT.txt) |
| `src/media/imu_embed.c`, `src/media/imu_embed.h` | `modules/imu_embedding/imu_embedding.c` — MOVFS, IMU FIFO, calibration, frame ring, protobuf and MOV append. Copyright (c) 2026 Wonder Lantern Z30 contributors | [MIT](licenses/Z30-MIT.txt) |
| `src/zfc_prism/loader/imu_embed.py` | `src/z30_extensions/features/gyro/imu_embedding.py` — stock checks and two hooks adapted to C 1.81 WLCP v2. Copyright (c) 2026 Wonder Lantern Z30 contributors | [MIT](licenses/Z30-MIT.txt) |
| `src/zfc_prism/loader/capture_native.py` | `features/video/rotation.py`, `features/connect/mtp_fast.py` | `MIT` |
| `src/zfc_prism/loader/capture_af.py` | `features/photo/af_frame_colour.py`, `features/photo/af_frame_colour_ui.py` | `LicenseRef-Wonder-Lantern-Community` |
| `src/zfc_prism/loader/capture_options.py` | `features/video/bitrate.py`, `features/nef/menu.py` (MIT), `features/video/bitrate_ui.py`, `features/photo/af_frame_colour_ui.py`, `features/liveview/red_night.py` (Community) | `LicenseRef-Wonder-Lantern-Community` with MIT attribution |
| `src/media/capture_options.h` | `features/liveview/red_night.py`, `features/liveview/red_night_ui.py` | `LicenseRef-Wonder-Lantern-Community` |
| `src/zfc_prism/host/soft_focus.py` | `src/z30_extensions/host/soft_focus.py` (algorithm from Z5 `soft_focus/soft_core.h`) | `LicenseRef-Wonder-Lantern-Community` |
| `src/zfc_prism/host/film_grain.py` | `src/z30_extensions/host/film_grain.py` (algorithm from Z5 `FILM` A52, MIT) | `LicenseRef-Wonder-Lantern-Community` / `MIT` |
| `src/zfc_prism/host/date_stamp.py` | `src/z30_extensions/host/date_stamp.py` (with inline `rgb_to_ycbcr_int`) | `LicenseRef-Wonder-Lantern-Community` |
| `src/zfc_prism/host/np3_yf4.py` | Format definitions from `src/z30_extensions/host/photo_lut.py` (`ZYF4`/`MP01`/`HS01`/`RG01`/`YS01`) | `LicenseRef-Wonder-Lantern-Community` |
| `src/media/photo_fx.h` | Adapted from `modules/soft_focus/soft_focus.c`, `modules/film_grain/film_grain.c`, `features/photo/date_stamp.py`, `features/photo/film_grain.py` | `LicenseRef-Wonder-Lantern-Community` |
| `src/media/fn_recipe.h`, `fn_recipe_abi.h`, `fn_shot.h`, Fn changes in `m11_sel.c`, `m9.c`, `m10.h`, `jpeg_previews.h`, `photo_fx.h`, `zfc_menu.c` | Session staging, validation, UI and strength conventions from `features/lut/{session,sdload,failure}.py` and `features/photo/{photo_lut,photo_lut_ui,photo_lut_strength_ui}.py`. C 1.81 worker, rollback journal and per-shot bank references implemented locally. Copyright (c) 2026 Wonder Lantern Z30 contributors | `LicenseRef-Wonder-Lantern-Community` |
| `src/media/fn_strip.c`, `src/media/fn_strip.h`, `src/zfc_prism/loader/fn_strip.py`, `tests/test_fn_strip.py`, `tools/verify_fn_strip.py` | Fn binding, dual-dial controls and State 9 strip adapted from `features/photo/{fn_zebra,fn_lut_strip,photo_lut_hud,photo_lut_ui}.py`. Copyright (c) 2026 Wonder Lantern Z30 contributors. No upstream PNGs or firmware data included. | `LicenseRef-Wonder-Lantern-Community` |
| `src/media/cloud_np3.c` | Adapted from `features/photo/cloud_np3.py` and `features/photo/photo_lut.py` (MIPU Direct-ISP) | `LicenseRef-Wonder-Lantern-Community` |
| `src/media/view_assist.h`, `src/zfc_prism/loader/view_assist.py` | Per-file preview checks and current-surface mask retirement adapted from `features/aspect/{raw_playback,mask}.py` for Z fc C 1.81. Copyright (c) 2026 Wonder Lantern Z30 contributors | [LicenseRef-Wonder-Lantern-Community](licenses/Wonder-Lantern.txt) |
| `src/media/live_photo.c`, `src/media/live_photo.h`, `src/zfc_prism/loader/live_photo.py`, `tools/build_live_photo.py`, `tests/test_live_photo.py`, `tools/verify_live_photo_qemu.py`, `docs/LIVE-PHOTO.md` | `research/live_photo/live_photo.c`, `features/research/live_photo.py`, `tests/test_live_photo.py` (MIT) and Live Photo design from `wonder-lantern-z5` (MIT). Relocated to Z fc C 1.81 verified addresses and dynamic Profile 3 Pool 16 `ID34`. Copyright (c) 2026 Wonder Lantern Z30 contributors; Copyright (c) 2026 Z5 Extensions contributors | [MIT](licenses/Z30-MIT.txt) / [MIT](licenses/Z5-Extensions-MIT.txt) |

> Note: Nikon firmware binaries and camera-specific resources are **not** included or relicensed here.
> The optional offline Flexible Color white-box converter inside `.local/wonder-lantern-z30/src/z30_extensions/host/cloud_np3/` is licensed separately under MIT-NC and is **not** copied into tracked files.
