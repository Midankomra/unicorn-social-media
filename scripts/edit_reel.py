#!/usr/bin/env python3
"""Edit raw gameplay clips into branded 9:16 (1080x1920) Instagram Reels.

Uses PyAV (FFmpeg bindings) + Pillow only — no external ffmpeg binary needed.

Features:
- Trims raw clips (--start, --duration; default max 45s)
- Converts landscape 16:9 clips into vertical 9:16 with a darkened blurred
  background + sharp centered gameplay + cyan/orange neon frame
- Scales/center-crops vertical clips cleanly to 1080x1920
- Overlays crisp @unicorn876999 hook banner (top) and handle pill (bottom)
- Syncs & preserves audio (AAC 128k), or handles silent clips cleanly
- Outputs H.264 (yuv420p, +faststart) targeting <= 22 MB for reliable upload
- Optionally saves a matching 9:16 cover image (--cover-out)

Usage:
  python3 scripts/edit_reel.py raw.mp4 assets/edited_reel.mp4 --title "PAYBACK 3 F1 STUNT" --cover-out assets/edited_cover.jpg
"""

from __future__ import annotations

import argparse
import re
import textwrap
from fractions import Fraction
from pathlib import Path

import av
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

OUT_W, OUT_H = 1080, 1920
TARGET_FPS = 30
MAX_BYTES = 22 * 1024 * 1024  # keep safely under 25 MB for GitHub media host

FONT_BOLD = "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"
FONT_REG = "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"

CYAN = (32, 227, 255)
ORANGE = (255, 126, 36)
WHITE = (245, 249, 255)
DARK_PILL = (10, 18, 30, 220)


def _derive_title(input_path: Path) -> str:
    stem = input_path.stem
    stem = re.sub(r"^drive_[A-Za-z0-9_-]+_", "", stem)
    stem = re.sub(r"[_-]+", " ", stem).strip()
    if not stem or stem.lower().startswith(("vid", "pxl", "screen", "img", "movie")):
        return "WAIT FOR THIS MOMENT"
    return stem.upper()[:42]


def _make_overlay(title: str, handle: str, fg_box: tuple[int, int, int, int] | None) -> Image.Image:
    """Create a transparent 1080x1920 RGBA overlay with hook banner and handle badge."""
    overlay = Image.new("RGBA", (OUT_W, OUT_H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    # Subtle cyan/orange framing lines around centered landscape gameplay
    if fg_box is not None:
        x1, y1, x2, y2 = fg_box
        draw.line((x1, y1 - 3, x2, y1 - 3), fill=(*CYAN, 235), width=6)
        draw.line((x1, y2 + 3, x2, y2 + 3), fill=(*ORANGE, 235), width=6)

    # Top hook title banner (kept clear of Instagram top UI safe zone)
    f_size = 56 if len(title) <= 22 else 46
    f_title = ImageFont.truetype(FONT_BOLD, f_size)
    lines = textwrap.wrap(title.upper(), width=22)[:2]
    line_h = f_size + 14
    box_h = len(lines) * line_h + 44
    box_y1 = 210
    box_y2 = box_y1 + box_h
    draw.rounded_rectangle(
        (84, box_y1, OUT_W - 84, box_y2),
        radius=26,
        fill=DARK_PILL,
        outline=(*CYAN, 215),
        width=3,
    )
    # Left orange accent bar inside banner
    draw.rounded_rectangle((100, box_y1 + 20, 110, box_y2 - 20), radius=5, fill=(*ORANGE, 255))

    ty = box_y1 + 22 + line_h // 2
    for idx, line in enumerate(lines):
        color = WHITE if idx == 0 else ORANGE
        draw.text((OUT_W // 2 + 6, ty + idx * line_h), line, font=f_title, fill=color, anchor="mm")

    # Bottom creator handle pill (kept clear of Instagram caption/audio overlay)
    f_handle = ImageFont.truetype(FONT_BOLD, 34)
    hb = draw.textbbox((0, 0), handle, font=f_handle)
    pw = hb[2] - hb[0] + 68
    ph = 64
    px = (OUT_W - pw) // 2
    py = OUT_H - 310
    draw.rounded_rectangle(
        (px, py, px + pw, py + ph),
        radius=32,
        fill=DARK_PILL,
        outline=(*ORANGE, 225),
        width=3,
    )
    draw.text((OUT_W // 2, py + ph // 2 + 1), handle, font=f_handle, fill=CYAN, anchor="mm")

    return overlay


def _compose_frame(pil_img: Image.Image, overlay: Image.Image) -> tuple[Image.Image, tuple[int, int, int, int] | None]:
    """Fit any frame into 1080x1920 cleanly and composite overlay."""
    w, h = pil_img.size
    ratio = w / h if h else 1.0
    target_ratio = OUT_W / OUT_H

    if ratio <= 0.8:
        # Vertical or near-vertical: aspect-fill crop
        scale = max(OUT_W / w, OUT_H / h)
        nw, nh = int(round(w * scale)), int(round(h * scale))
        resized = pil_img.resize((nw, nh), Image.Resampling.BILINEAR)
        left = (nw - OUT_W) // 2
        top = (nh - OUT_H) // 2
        canvas = resized.crop((left, top, left + OUT_W, top + OUT_H)).convert("RGBA")
        fg_box = None
    else:
        # Landscape or square: blurred darkened bg + crisp centered gameplay
        # Blur at low resolution first for fast encoding
        bg_small = pil_img.resize((OUT_W // 4, OUT_H // 4), Image.Resampling.BILINEAR)
        bg_small = bg_small.filter(ImageFilter.GaussianBlur(radius=9))
        bg_small = ImageEnhance.Brightness(bg_small).enhance(0.38)
        canvas = bg_small.resize((OUT_W, OUT_H), Image.Resampling.BILINEAR).convert("RGBA")

        fg_w = OUT_W
        fg_h = int(round(OUT_W / ratio))
        if fg_h > int(OUT_H * 0.62):
            fg_h = int(OUT_H * 0.62)
            fg_w = int(round(fg_h * ratio))
        fg = pil_img.resize((fg_w, fg_h), Image.Resampling.BILINEAR)
        fx = (OUT_W - fg_w) // 2
        fy = (OUT_H - fg_h) // 2
        canvas.paste(fg, (fx, fy))
        fg_box = (fx, fy, fx + fg_w, fy + fg_h)

    return Image.alpha_composite(canvas, overlay).convert("RGB"), fg_box


def _calc_video_bitrate(duration_s: float, has_audio: bool) -> int:
    audio_bps = 128_000 if has_audio else 0
    total_bps = int((MAX_BYTES * 8) / max(duration_s, 1.0))
    video_bps = max(600_000, min(3_800_000, total_bps - audio_bps - 100_000))
    return video_bps


def edit_reel(
    input_path: Path,
    output_path: Path,
    *,
    title: str | None = None,
    handle: str = "@unicorn876999",
    start_s: float = 0.0,
    duration_s: float = 45.0,
    cover_out: Path | None = None,
) -> dict[str, object]:
    if not input_path.exists():
        raise FileNotFoundError(f"Input clip not found: {input_path}")

    hook_title = (title or _derive_title(input_path)).strip()
    output_path.parent.mkdir(parents=True, exist_ok=True)

    with av.open(str(input_path)) as inp:
        v_in = inp.streams.video[0]
        v_in.thread_type = "AUTO"
        a_in = inp.streams.audio[0] if inp.streams.audio else None

        src_duration = float(inp.duration / av.time_base) if inp.duration else duration_s
        eff_duration = max(1.0, min(duration_s, max(0.0, src_duration - start_s)))
        end_s = start_s + eff_duration
        has_audio = a_in is not None

        # Pre-compute foreground box from source aspect ratio
        src_w, src_h = v_in.codec_context.width, v_in.codec_context.height
        ratio = src_w / src_h if src_h else 1.0
        fg_box: tuple[int, int, int, int] | None = None
        if ratio > 0.8:
            fg_w = OUT_W
            fg_h = int(round(OUT_W / ratio))
            if fg_h > int(OUT_H * 0.62):
                fg_h = int(OUT_H * 0.62)
                fg_w = int(round(fg_h * ratio))
            fx = (OUT_W - fg_w) // 2
            fy = (OUT_H - fg_h) // 2
            fg_box = (fx, fy, fx + fg_w, fy + fg_h)

        overlay = _make_overlay(hook_title, handle, fg_box)
        video_bps = _calc_video_bitrate(eff_duration, has_audio)

        with av.open(str(output_path), mode="w", options={"movflags": "+faststart"}) as out:
            v_out = out.add_stream("libx264", rate=TARGET_FPS)
            v_out.width = OUT_W
            v_out.height = OUT_H
            v_out.pix_fmt = "yuv420p"
            v_out.bit_rate = video_bps
            v_out.options = {
                "preset": "veryfast",
                "profile": "high",
                "level": "4.0",
                "g": str(TARGET_FPS * 2),
                "bf": "2",
            }

            a_out = None
            resampler = None
            if a_in is not None:
                a_out = out.add_stream("aac", rate=44100)
                a_out.bit_rate = 128_000
                resampler = av.AudioResampler(format="fltp", layout="stereo", rate=44100)

            next_frame_idx = 0
            cover_saved = False
            cover_target_s = min(eff_duration * 0.35, 2.0)

            streams_to_decode = [v_in] + ([a_in] if a_in is not None else [])
            for packet in inp.demux(streams_to_decode):
                if packet.stream.type == "video":
                    for frame in packet.decode():
                        ts = float(frame.time) if frame.time is not None else (next_frame_idx / TARGET_FPS)
                        if ts < start_s:
                            continue
                        if ts > end_s:
                            break
                        rel_ts = ts - start_s
                        pil_img = frame.to_image()
                        composed, _ = _compose_frame(pil_img, overlay)

                        if cover_out is not None and not cover_saved and rel_ts >= cover_target_s:
                            cover_out.parent.mkdir(parents=True, exist_ok=True)
                            composed.save(cover_out, format="JPEG", quality=92, optimize=True)
                            cover_saved = True

                        # Duplicate/skip to align cleanly to TARGET_FPS
                        target_idx = int(round(rel_ts * TARGET_FPS))
                        while next_frame_idx <= target_idx:
                            vf = av.VideoFrame.from_image(composed)
                            vf.pts = next_frame_idx
                            vf.time_base = Fraction(1, TARGET_FPS)
                            for pkt in v_out.encode(vf):
                                out.mux(pkt)
                            next_frame_idx += 1

                elif packet.stream.type == "audio" and a_out is not None and resampler is not None:
                    for frame in packet.decode():
                        ts = float(frame.time) if frame.time is not None else 0.0
                        if ts < start_s or ts > end_s:
                            continue
                        for rframe in resampler.resample(frame):
                            rframe.pts = None
                            for pkt in a_out.encode(rframe):
                                out.mux(pkt)

            # Flush encoders
            for pkt in v_out.encode():
                out.mux(pkt)
            if a_out is not None:
                if resampler is not None:
                    for rframe in resampler.resample(None):
                        rframe.pts = None
                        for pkt in a_out.encode(rframe):
                            out.mux(pkt)
                for pkt in a_out.encode():
                    out.mux(pkt)

            # Fallback cover if clip was shorter than cover_target_s
            if cover_out is not None and not cover_saved:
                with av.open(str(output_path)) as check_in:
                    for f in check_in.decode(video=0):
                        cover_out.parent.mkdir(parents=True, exist_ok=True)
                        f.to_image().save(cover_out, format="JPEG", quality=92, optimize=True)
                        break

    size_bytes = output_path.stat().st_size
    return {
        "input": str(input_path),
        "output": str(output_path),
        "title": hook_title,
        "resolution": f"{OUT_W}x{OUT_H}",
        "fps": TARGET_FPS,
        "duration_s": round(eff_duration, 2),
        "frames_written": next_frame_idx,
        "has_audio": has_audio,
        "size_mb": round(size_bytes / (1024 * 1024), 2),
        "cover": str(cover_out) if cover_out else None,
    }


def main() -> int:
    import json

    parser = argparse.ArgumentParser(description="Edit raw gameplay clip into a branded 9:16 Instagram Reel")
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--title", help="Top hook banner text (auto-derived from filename if omitted)")
    parser.add_argument("--handle", default="@unicorn876999")
    parser.add_argument("--start", type=float, default=0.0, help="Start offset in seconds")
    parser.add_argument("--duration", type=float, default=45.0, help="Max output duration in seconds")
    parser.add_argument("--cover-out", type=Path, help="Optional output path for matching 9:16 cover JPEG")
    args = parser.parse_args()

    stats = edit_reel(
        args.input,
        args.output,
        title=args.title,
        handle=args.handle,
        start_s=args.start,
        duration_s=args.duration,
        cover_out=args.cover_out,
    )
    print(json.dumps(stats, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
