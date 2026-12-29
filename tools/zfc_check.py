"""Read-only Nikon Z fc Prism diagnostics for an SD card, export directory or JPEG.

Run with Python 3.10+. No firmware, USB access or external packages are needed.
FFmpeg is used only when requested, on a temporary copy of the embedded MP4.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

PRE = ("关闭", "仅测量", "预拍 3 张", "预拍 5 张")
LIVE = ("关闭", "仅测试", "开启")
MASK = ("关闭", "XPAN", "2.35:1", "16:9", "1:1")
SCOPE = ("标准", "RGB", "波形图", "分量", "曝光色")
EVF = ("无提交", "画布不可用", "未满足照片取景条件", "画幅关闭或视口无效", "无需补画", "已补画")
STAGE = ("正常", "控件不可见", "辅助显示关闭", "画布不可用", "画面已切换或缓冲区不可用",
         "直方图窗口无效", "未取得图像平面", "外部显示")
RESULT = (
    "暂无结果", "已保存实况副本", "仅测试完成，未合成实况", "未取得有效取景帧",
    "拍摄条件未满足", "可用内存不足", "内存模式切换失败", "编码器错误",
    "半按时间过短", "未取得 JPEG 原片", "视频片段合成失败", "文件写入失败", "录制达到时限",
)
BLOCKS = (
    "非照片取景", "界面未就绪", "控件 2D 忙", "控件 2A 忙", "拍摄属性 188C 非零", "卡未就绪",
    "文件任务 1 忙", "文件任务 2 忙", "有待处理的拍摄请求", "拍摄服务忙", "非照片内存模式",
    "录像资源被占用", "编码器忙", "预拍摄未关闭",
)
LOG_LENGTHS = {"LPLOG.BIN": (2176,), "VIEWLOG.BIN": (96, 128), "LPV.BIN": (32,),
               "PRECFG.BIN": (32,), "VIEWCFG.BIN": (16,), "FXCFG.BIN": (64,)}
U32 = 0xFFFFFFFF


def _checksum(words):
    value = 0
    for word in words:
        value = ((value * 33) ^ word) & U32
    return value


def _pair(value):
    return [value & 0xFFFF, value >> 16]


def _name(names, index):
    return names[index] if index < len(names) else f"未知值 {index}"


def parse_log(name: str, data: bytes) -> dict:
    """Decode only known layouts. Never diagnose a setting from a truncated file."""
    name = name.upper()
    if name not in LOG_LENGTHS or len(data) not in LOG_LENGTHS[name]:
        raise ValueError(f"不支持的文件或长度（{len(data)} 字节）")
    w = struct.unpack(f"<{len(data) // 4}I", data)
    if name in ("LPV.BIN", "PRECFG.BIN"):
        magic, modes = (b"LVP1", LIVE) if name == "LPV.BIN" else (b"WPC1", PRE)
        if (data[:4] != magic or w[1] >= len(modes) or any(w[2:7])
                or w[7] != (~(w[0] + w[1]) & U32)):
            raise ValueError("配置格式、档位或校验值错误")
        return dict(mode=w[1], label=modes[w[1]])
    if name == "FXCFG.BIN":
        maxima = (3, 2, 2, 2, 6, 1, 5, 7, 16)
        if (data[:4] != b"FXC1" or w[1] != 1 or w[15] != _checksum(w[:15]) or not w[6]
                or any(v > hi for v, hi in zip(w[2:11], maxima))):
            raise ValueError("照片效果配置无效")
        return dict(np3_slot=w[10], lut_strength=(100, 75, 50, 25)[w[2]])
    if name == "VIEWCFG.BIN":
        a, b = w[1:3]
        if data[:4] == b"VEW1":
            cfg = w[3] & 0xFFFF
            if (a > 2 or b > 2 or cfg & 255 > 7 or cfg >> 8 > 3 or
                    w[3] >> 16 != (0xA55A ^ a ^ (b << 4) ^ cfg)):
                raise ValueError("旧版 VEW1 取景配置校验失败")
            return dict(scope=SCOPE[1], mask=MASK[0], hist=cfg >> 8, legacy=True)
        rot = ((b << 7) | (b >> 25)) & U32
        if (data[:4] != b"VEW2" or w[3] != (0xA55A5AA5 ^ a ^ rot)
                or any(data[i] > limit for i, limit in zip((4, 5, 6, 8, 9, 10), (2, 4, 4, 2, 7, 3)))):
            raise ValueError("需要有效的 VEW2 取景配置")
        return dict(scope=SCOPE[data[5]], mask=MASK[data[6]], hist=data[10])
    if name == "VIEWLOG.BIN":
        if data[:4] != b"VEW2" or w[23] >= len(MASK):
            raise ValueError("无效的 VEW2 取景日志")
        view = dict(render_calls=w[8], scope_hits=w[9], plane_misses=w[10],
                    fail_stage=w[11] & 255, crop_hits=w[11] >> 8, seen_screens=w[16],
                    canvas=_pair(w[18]), source=_pair(w[21]), encoded=_pair(w[22]),
                    mask=MASK[w[23]], evf=None)
        if len(data) == 128:
            if not w[24] or w[29] > w[24] or w[31] >= len(EVF):
                raise ValueError("取景器统计不一致")
            view["evf"] = dict(calls=w[24], ui=w[25] & 255, movie=(w[25] >> 8) & 255,
                               mask=w[25] >> 24, output=w[26] & 255,
                               rect=_pair(w[27]) + _pair(w[28]), drawn=w[29], status=w[31])
        return view

    # LPL1 snapshot. The producer skips word 31, including its multiplication.
    if (data[:4] != b"LPL1" or w[1:3] != (1, 2176) or w[3] >= len(LIVE)
            or w[4] > 3 or w[6] >= len(RESULT) or w[21] > 1 or w[23] != min(64, w[22])
            or _checksum(w[:31] + w[32:]) != w[31]):
        raise ValueError("LPL1 版本、长度、记录数或校验值错误")
    events = []
    for i in range(w[23]):
        seq, kind, ms, *args = w[32 + 8*i:40 + 8*i]
        if seq != w[22] - w[23] + i + 1:
            raise ValueError("事件序号不连续，可能在记录过程中导出，请重新导出")
        events.append(dict(seq=seq, kind=kind, ms=ms, data=args))
    last = events[-1] if events else None
    refused = last["data"][0] if w[6] == 4 and last and last["kind"] == 2 else 0
    skipped = 0
    no_idr = False
    if last and last["kind"] == 10 and last["data"][0] == w[6]:
        # Do not attribute a prior shot's keyframe adjustment to a new one.
        for event in reversed(events[:-1]):
            if event["kind"] in (1, 2, 10):
                break
            if event["kind"] == 16 and w[6] == 10:
                no_idr = True
            if event["kind"] == 8 and w[6] == 1:
                skipped = event["data"][4]
                break
    return dict(mode=w[3], installed=w[4], step=w[5], result=w[6], hold=w[7],
                owned=w[8], sessions=w[9], saved=w[10], fps=w[11] / 10, real=w[16],
                copy_errors=w[18], encoder_error=w[19], status=w[20], pre_active=bool(w[21]),
                skipped_before_idr=skipped, no_idr=no_idr,
                blocked=[s for i, s in enumerate(BLOCKS) if refused & (1 << i)],
                live_blocked=[s for i, s in enumerate(BLOCKS) if w[27] & (1 << i)],
                now_ms=w[28], view_kind=(w[29] >> 8) & 0xFF, ui_phase=(w[29] >> 16) & 0xFF,
                overlay_busy=(w[29] >> 24) & 3, exported_seq=w[30],
                events=events)


def _boxes(data: bytes):
    """Read one level of the small, fixed-layout movie produced by lp_moov."""
    pos = 0
    boxes = {}
    while pos < len(data):
        if pos + 8 > len(data):
            raise ValueError("视频索引被截断")
        length, name = struct.unpack_from(">I4s", data, pos)
        if length < 8 or pos + length > len(data) or name in boxes:
            raise ValueError("视频索引长度或数量错误")
        boxes[name] = data[pos + 8:pos + length]
        pos += length
    return boxes


def _movie_info(moov, payload, still_us):
    def numbers(table):
        if len(table) % 4:
            raise ValueError("视频帧表被截断")
        return struct.unpack(f">{len(table)//4}I", table)

    try:
        mdia = _boxes(_boxes(_boxes(moov)[b"trak"])[b"mdia"])
        scale, duration = struct.unpack_from(">II", mdia[b"mdhd"], 12)
        st = _boxes(_boxes(mdia[b"minf"])[b"stbl"])
        sizes = numbers(st[b"stsz"])
        times = numbers(st[b"stts"])
        keys = numbers(st[b"stss"])
        avc = _boxes(st[b"stsd"][8:])[b"avc1"]
        width, height = struct.unpack_from(">HH", avc, 24)
        if (not width or not height or len(_boxes(avc[78:])[b"avcC"]) < 8
                or len(sizes) < 4 or sizes[1] or sizes[2] != len(sizes) - 3
                or not all(sizes[3:]) or sum(sizes[3:]) != payload
                or numbers(st[b"stco"]) != (0, 1, 40)
                or numbers(st[b"stsc"]) != (0, 1, 1, sizes[2], 1)):
            raise ValueError("视频帧位置或大小与 mdat 不符")
        if (len(keys) < 3 or keys[1] != len(keys) - 2 or keys[2] != 1
                or keys[-1] > sizes[2] or list(keys[2:]) != sorted(set(keys[2:]))):
            raise ValueError("视频关键帧表无效")
        if (not scale or len(times) < 4 or 2 + 2 * times[1] != len(times)
                or not all(times[2:]) or sum(times[2::2]) != sizes[2]
                or sum(n * t for n, t in zip(times[2::2], times[3::2])) != duration
                or not 0 <= still_us * scale < duration * 1_000_000):
            raise ValueError("视频时长、帧数或照片时间点无效")
    except (KeyError, struct.error) as exc:
        raise ValueError("缺少 Z fc 实况视频轨道或帧表") from exc
    return dict(width=width, height=height, frames=sizes[2], duration_ms=round(duration * 1000 / scale),
                still_us=still_us)


def _motion_span(stream, size):
    """Locate the exact Z fc LVP payload. Never accept a marker string as a movie."""
    head = stream.read(6)
    if len(head) != 6 or head[:2] != b"\xff\xd8":
        raise ValueError("缺少 JPEG 文件头")
    if head[2:4] != b"\xff\xe1":
        return None
    xmp = stream.read(max(0, int.from_bytes(head[4:6], "big") - 2))
    prefix = b"http://ns.adobe.com/xap/1.0/\0"
    if not xmp.startswith(prefix) or b"MotionPhoto" not in xmp:
        return None
    xml = xmp[len(prefix):]
    if b"<!" in xml:
        raise ValueError("不支持的 XMP 结构")
    try:
        root = ET.fromstring(xml)
        attrs = {k: v for el in root.iter() for k, v in el.attrib.items()}
        camera = "{http://ns.google.com/photos/1.0/camera/}"
        if attrs[camera + "MotionPhoto"] != "1":
            raise ValueError
        still_us = int(attrs[camera + "MotionPhotoPresentationTimestampUs"])
        n = int(attrs["{http://ns.oplus.com/photos/1.0/camera/}VideoLength"])
        item = "{http://ns.google.com/photos/1.0/container/item/}"
        lengths = [int(el.attrib[item + "Length"]) for el in root.iter()
                   if el.get(item + "Semantic") == "MotionPhoto" and el.get(item + "Mime") == "video/mp4"]
        if lengths != [n + 32] or n < 48 or n > 32 * 1024**2 or n + 58 + len(xmp) + 6 > size:
            raise ValueError
    except (ET.ParseError, ValueError, LookupError) as err:
        raise ValueError("实况 XMP 或视频长度不一致") from err
    start = size - n - 32
    stream.seek(size - 32)
    tail = b"SEFH" + struct.pack("<6I", 107, 1, 0x0A300000, n+24, n+24, 24) + b"SEFT"
    if stream.read(32) != tail:
        raise ValueError("SEFT 尾部缺失或长度不符")
    stream.seek(start - 26)
    if stream.read(26) != b"\xff\xd9\0\0\x30\x0a\x10\0\0\0MotionPhoto_Data":
        raise ValueError("JPEG 结束符或实况分隔符错误")
    pos = start
    payload = 0
    for expected in (b"ftyp", b"mdat", b"moov"):
        if pos + 8 > start + n:
            raise ValueError("MP4 被截断")
        stream.seek(pos)
        header = stream.read(8)
        length = int.from_bytes(header[:4], "big")
        if len(header) != 8 or header[4:] != expected or length <= 8 or pos + length > start + n:
            raise ValueError(f"MP4 的 {expected.decode()} 数据块无效")
        if expected == b"ftyp" and (length != 32 or stream.read(4) != b"isom"):
            raise ValueError("不支持的视频文件类型")
        if expected == b"mdat":
            payload = length - 8
        if expected == b"moov":
            if length > 0x4000:
                raise ValueError("视频索引超过机身写入上限")
            movie = _movie_info(stream.read(length - 8), payload, still_us)
        pos += length
    if pos != start + n:
        raise ValueError("MP4 边界不一致")
    return start, n, movie


def decode_clip(data: bytes) -> int:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise FileNotFoundError("未安装 FFmpeg，无法解码")
    with tempfile.TemporaryDirectory(prefix="zfc-preview-") as temp:
        path = Path(temp) / "clip.mp4"
        path.write_bytes(data)
        res = subprocess.run(
            [ffmpeg, "-nostdin", "-v", "error", "-xerror", "-protocol_whitelist", "file",
             "-f", "mov", "-i", str(path), "-map", "0:v:0", "-fps_mode", "passthrough",
             "-progress", "pipe:1", "-f", "null", "-"],
            capture_output=True, timeout=45, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    counts = re.findall(rb"(?m)^frame=(\d+)", res.stdout)
    if res.returncode or not counts or int(counts[-1]) < 1:
        raise ValueError("FFmpeg 未能完整解码内嵌视频")
    return int(counts[-1])


def inspect_photo(path: Path, *, decode=False, extract: Path | None = None) -> dict:
    with path.open("rb") as stream:
        size = stream.seek(0, 2)
        stream.seek(0)
        span = _motion_span(stream, size)
        if span is None:
            if re.search(r"(^|_)LVP_\d{4}$", path.stem, re.I) or extract:
                raise ValueError("未找到 Z fc 实况 XMP，文件可能被重存或裁掉了视频")
            return dict(file=path.name, kind="jpeg")
        start, length, movie = span
        result = dict(file=path.name, kind="lvp", video_bytes=length, decoded_frames=None, **movie)
        if decode or extract:
            stream.seek(start)
            data = stream.read(length)
            if len(data) != length:
                raise ValueError("读取时视频被截断")
            if decode:
                result["decoded_frames"] = decode_clip(data)
                if result["decoded_frames"] != result["frames"]:
                    raise ValueError("解码帧数与 MP4 帧表不一致")
            if extract:
                if extract.suffix.lower() != ".mp4":
                    raise ValueError("另存文件须使用 .mp4 扩展名")
                try:
                    out = extract.open("xb")
                except FileExistsError as exc:
                    raise FileExistsError("目标文件已存在，请换一个名称") from exc
                try:
                    with out:
                        if out.write(data) != length:
                            raise OSError("写入 MP4 不完整")
                except OSError:
                    extract.unlink(missing_ok=True)
                    raise
                result["extracted"] = str(extract)
    return result


def _evidence(folder: Path):
    """Only inspect named exports and LVP copies, never recurse into other folders."""
    zfc = folder / "ZFC" if (folder / "ZFC").is_dir() else folder
    root = zfc.parent if zfc.name.upper() == "ZFC" else folder
    for entry in zfc.iterdir():
        if entry.name.upper() in LOG_LENGTHS and entry.is_file():
            yield entry
    dcim = root / "DCIM"
    if not dcim.is_dir() and folder.name.upper() == "DCIM":
        dcim = folder
    dirs = {folder}
    if dcim.is_dir():
        dirs.add(dcim)
        dirs.update(p for p in dcim.iterdir() if p.is_dir() and re.fullmatch(r"\d{3}.{5}", p.name))
    copies = (f for directory in dirs for f in directory.iterdir()
              if re.fullmatch(r"LVP_\d{4}\.JPG", f.name, re.I) and f.is_file())
    # Bound work on cards containing years of footage.
    yield from sorted(copies, key=lambda f: (f.stat().st_mtime_ns, str(f)), reverse=True)[:5]


def _findings(logs: dict, photos: list) -> list[str]:
    hints = []
    view = logs.get("VIEWLOG.BIN")
    if view:
        evf = view["evf"]
        if evf is None:
            hints.append("96 字节日志没有取景器遮罩提交记录。打开画幅后切到取景器，再导出一次。")
        elif evf["status"] == 1:
            hints.append("取景器画布不可用。记录切屏方向和触发时机，待画面稳定后再导出。")
        elif evf["status"] == 2:
            hints.append(f"上次取景器提交被拒。界面值 {evf['ui']:#x}，照片/视频值 {evf['movie']}，"
                         f"面板输出位 {evf['output'] & 1}。在照片取景状态复测。")
        elif evf["status"] == 3 and evf["mask"]:
            hints.append("提交时画幅已开启，但没有有效的遮罩区域。检查切屏、放大取景或视口变化。")
        if view["plane_misses"]:
            hints.append("有取景帧未取得图像平面。可用标准直方图作对照，计数本身不能换算为丢帧率。")
        if view["fail_stage"] in (3, 4, 5, 6):
            hints.append("最近一次取景绘制记录为“" + _name(STAGE, view["fail_stage"]) + "”。")
    fx = logs.get("FXCFG.BIN")
    if fx and fx["np3_slot"]:
        hints.append(f"已保存创意色彩 NP3 {fx['np3_slot']:02d} 档。固定彩色场景，仅切换创意色彩开关，比较半按前后。")

    log, cfg, pre = (logs.get(k, {}) for k in ("LPLOG.BIN", "LPV.BIN", "PRECFG.BIN"))
    if log and cfg and log["mode"] != cfg["mode"]:
        hints.append("导出时的实况档位和保存配置不同。可能是旧日志、配置更改或预拍摄互斥，请同次开机复测。")
    if log and pre and log["pre_active"] != bool(pre["mode"]):
        hints.append("导出时预拍摄状态与卡上配置不同，不能把两份文件当作同一次拍摄。")
    mode = log.get("mode", cfg.get("mode"))
    if log.get("pre_active", pre.get("mode")):
        hints.append("预拍摄与实况互斥，连“仅测量”也会阻止实况启动。先关闭预拍摄，再选实况“开启”。")
    elif mode == 0:
        hints.append("实况处于关闭档。要录制请在「扩展功能 → 拍摄选项 → 实况照片」选择“开启”。")
    elif mode == 1:
        hints.append("“仅测试”只用于检查帧源，不生成实况副本。再切一档至“开启”。")
    if log:
        if log["status"] == 3:
            hints.append("机身请求重启。停止拍摄，等写入结束并保留日志，按机身提示处理。")
        elif log["status"] == 2:
            hints.append("导出时仍在处理，等待机身空闲后重新导出。")
        elif log["result"] == 8:
            hints.append("半按未满 300 毫秒或有效帧不足 10 帧。保持半按约 3 秒再全按，避免直接按到底。")
        elif log["result"] == 9:
            hints.append("确认画质包含 JPEG。仅 RAW 或未收到原片完成事件时无法生成副本。")
        elif log["no_idr"]:
            hints.append("片段中没有能保留至少 10 帧的起始关键帧。已停止合成，检查静态原片。")
        elif log["result"] == 10:
            hints.append("未合成出可用视频。保留原片与实况日志，检查视频帧和编码器记录。")
        elif log["skipped_before_idr"]:
            hints.append(f"合成时跳过片头 {log['skipped_before_idr']} 帧，从可独立解码的关键帧开始。")
        elif log["result"] == 11:
            hints.append("检查可用空间、存储卡写保护及连续同名文件。保留原片和现有副本。")
        elif log["blocked"]:
            hints.append("上次启动被拒的条件包括 " + "、".join(log["blocked"]) + "。")
        elif mode == 2 and log["sessions"] == 0:
            hints.append("日志中还没有实况会话。试用机身快门半按约 3 秒再全按，USB 对焦指令不等同于实体半按。")
        if log["saved"] and not photos:
            hints.append("日志记有保存成功，但所选范围内没找到副本。到原片所在 DCIM 子目录查找 LVP 文件。")
    if mode is not None or photos:
        hints.append("DSC 原片保持静态，实况视频在另存的 LVP_*.JPG 内。遇到重名时副本编号可能顺延。")
    if any(p["kind"] == "lvp" for p in photos):
        hints.append("手机只显示静态图时，可单独打开 LVP 副本并另存视频，区分视频损坏和相册识别问题。")
    return hints


def inspect_path(path: Path, *, decode=False, extract=None) -> dict:
    if not path.exists():
        raise FileNotFoundError(path)
    if extract and (not path.is_file() or path.suffix.lower() not in (".jpg", ".jpeg")):
        raise ValueError("另存视频时请选择一张实况 JPG")
    logs, photos, errors = {}, [], {}
    for f in ([path] if path.is_file() else _evidence(path)):
        name = f.name.upper()
        try:
            if name in LOG_LENGTHS:
                with f.open("rb") as stream:
                    logs[name] = parse_log(name, stream.read(max(LOG_LENGTHS[name]) + 1))
            elif f.suffix.lower() in (".jpg", ".jpeg"):
                photo = inspect_photo(f, decode=decode, extract=extract)
                photo["file"] = f.name if path.is_file() else f"{f.parent.name}/{f.name}"
                photos.append(photo)
            else:
                raise ValueError("请选择取景或实况日志、配置、JPG 或存储卡目录")
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            errors[f"{f.parent.name}/{f.name}"] = str(exc)
    if not (logs or photos or errors):
        errors["目录"] = "未找到支持的 ZFC 日志、配置或 LVP 实况副本。也可以单独选择文件。"
    return dict(logs=logs, photos=photos, errors=errors, hints=_findings(logs, photos))


def format_report(report: dict) -> str:
    logs = report["logs"]
    lines = []
    if "VIEWCFG.BIN" in logs:
        cfg = logs["VIEWCFG.BIN"]
        suffix = "（旧版配置，画幅与监看图使用默认值）" if cfg.get("legacy") else ""
        lines.append(f"取景设置   画幅 {cfg['mask']}，直方图模式 {cfg['scope']}{suffix}")
    if "VIEWLOG.BIN" in logs:
        v = logs["VIEWLOG.BIN"]
        lines.append(f"取景记录   画幅 {v['mask']}，绘制入口 {v['render_calls']} 次，"
                     f"监看图 {v['scope_hits']} 次，未取得图像 {v['plane_misses']} 次")
        if v["evf"]:
            e = v["evf"]
            x, y, w, h = e["rect"]
            lines.append(f"取景器   提交 {e['calls']} 次，补画 {e['drawn']} 次，"
                         f"最近一次{EVF[e['status']]}，视口 ({x}, {y}) {w}×{h}")
    for name, label in (("PRECFG.BIN", "预拍摄"), ("LPV.BIN", "实况照片")):
        if name in logs:
            lines.append(f"{label}设置   {logs[name]['label']}")
    if "FXCFG.BIN" in logs:
        slot = logs["FXCFG.BIN"]["np3_slot"]
        lines.append("创意色彩设置   " + (f"NP3 {slot:02d} 档" if slot else "关闭"))
    if "LPLOG.BIN" in logs:
        lp = logs["LPLOG.BIN"]
        lines.append(f"实况记录   导出时{LIVE[lp['mode']]}，启动 {lp['sessions']} 次，保存 {lp['saved']} 次")
        lines.append(f"最近结果   {_name(RESULT, lp['result'])}，上次会话有效帧 {lp['real']}，"
                     f"帧率 {lp['fps']:.1f}，复制错误 {lp['copy_errors']} 次")
        if lp.get("now_ms") or lp.get("live_blocked"):
            blocked_txt = "、".join(lp["live_blocked"]) if lp.get("live_blocked") else "无"
            lines.append(f"实时状态   运行 {lp.get('now_ms', 0)} ms，界面 {lp.get('ui_phase', 0)}，"
                         f"取景类型 {lp.get('view_kind', 0):#x}，阻塞 {blocked_txt}")
    for p in report["photos"]:
        label = "普通 JPEG 或未检测到 Z fc 实况结构"
        if p["kind"] == "lvp":
            frames = p["decoded_frames"]
            label = (f"内嵌 MP4 {p['width']}×{p['height']}，{p['duration_ms']/1000:.2f} 秒，"
                     f"{p['video_bytes']:,} 字节，" +
                     (f"解码 {frames} 帧" if frames else f"帧表 {p['frames']} 帧，未解码"))
        lines.append(f"{p['file']}   {label}")
        if p.get("extracted"):
            lines.append("已另存至 " + p["extracted"])
    lines.extend(f"检查失败   {k}  {msg}" for k, msg in report["errors"].items())
    if report["hints"]:
        lines += ["", "排查提示", *["• " + h for h in report["hints"]]]
    return "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("path", type=Path, help="SD 根目录、ZFC 导出目录、单个日志或 JPG")
    ap.add_argument("--json", action="store_true", help="输出机器可读的 JSON")
    ap.add_argument("--decode", action="store_true", help="用 FFmpeg 验证视频解码")
    ap.add_argument("--extract", type=Path, metavar="CLIP.mp4", help="从一张实况 JPG 另存内嵌视频，不覆盖已有文件")
    args = ap.parse_args(argv)
    try:
        report = inspect_path(args.path, decode=args.decode, extract=args.extract)
    except (OSError, ValueError) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(json.dumps(report, ensure_ascii=False, indent=2) if args.json else format_report(report))
    return int(bool(report["errors"]))


if __name__ == "__main__":
    raise SystemExit(main())
