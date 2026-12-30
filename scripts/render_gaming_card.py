#!/usr/bin/env python3
"""Reusable 1080x1080 Instagram gaming graphic generator for @unicorn876999.

Supports 3 clean layouts matching the neon cyan & orange brand kit:
  - poll: 2-3 option A/B(/C) challenge or debate cards
  - tips: numbered pro tips / top-3 gaming list
  - debate: bold "hot take" / question graphic with CTA pill

Usage:
  python3 scripts/render_gaming_card.py --out assets/out.jpg --json payload.json
  python3 scripts/render_gaming_card.py --layout tips --title-top "3 SETTINGS" --title-accent "PROS CHANGE" --subtitle "Do this before your next ranked match" --items "Turn off motion blur|Sharper aim in fast fights;Raise FOV slightly|Spot flankers earlier;Cap FPS for stability|Smoother frame pacing" --cta "SAVE & SHARE WITH YOUR SQUAD" --out assets/test_tips.jpg
"""

from __future__ import annotations

import argparse
import json
import textwrap
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_BG = ROOT_DIR / "assets" / "poll_card_bg.jpg"
FONT_BOLD = "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"
FONT_REG = "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"

CYAN = (32, 227, 255)
ORANGE = (255, 126, 36)
WHITE = (245, 249, 255)
MUTED = (176, 194, 214)
CARD_BG = (11, 20, 34, 218)
DARK_PILL = (10, 18, 30, 228)


def load_font(path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, size=size)


def render_card(
    *,
    bg_path: Path,
    out_path: Path,
    layout: str,
    handle: str,
    title_top: str,
    title_accent: str,
    subtitle: str,
    items: list[tuple[str, str]],
    cta: str,
    badge_text: str = "",
) -> None:
    size = 1080
    bg = Image.open(bg_path).convert("RGBA").resize((size, size), Image.Resampling.LANCZOS)
    overlay = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    # Dark translucent center frame for high readability
    draw.rounded_rectangle((84, 106, size - 84, size - 106), radius=34, fill=(5, 10, 20, 138))

    # Top handle pill
    f_pill = load_font(FONT_BOLD, 27)
    pill_label = f"{handle}  •  {badge_text}" if badge_text else handle
    pill_bbox = draw.textbbox((0, 0), pill_label, font=f_pill)
    pill_w = pill_bbox[2] - pill_bbox[0] + 56
    pill_h = 52
    pill_x = (size - pill_w) // 2
    pill_y = 142
    draw.rounded_rectangle(
        (pill_x, pill_y, pill_x + pill_w, pill_y + pill_h),
        radius=26,
        fill=DARK_PILL,
        outline=(*CYAN, 220),
        width=2,
    )
    draw.text((size // 2, pill_y + pill_h // 2), pill_label, font=f_pill, fill=CYAN, anchor="mm")

    # Auto-scale title font if long
    max_len = max(len(title_top), len(title_accent), 1)
    title_size = 72 if max_len <= 14 else (60 if max_len <= 18 else 50)
    f_title = load_font(FONT_BOLD, title_size)
    f_sub = load_font(FONT_REG, 28)

    draw.text((size // 2, 256), title_top, font=f_title, fill=WHITE, anchor="mm")
    draw.text((size // 2, 330), title_accent, font=f_title, fill=ORANGE, anchor="mm")
    if subtitle:
        sub_lines = textwrap.wrap(subtitle, width=44)[:2]
        for i, line in enumerate(sub_lines):
            draw.text((size // 2, 392 + i * 34), line, font=f_sub, fill=MUTED, anchor="mm")

    area_top, area_bottom = 452, 868

    if layout in {"poll", "tips"} and items:
        count = min(len(items), 3)
        chosen = items[:count]
        card_x1, card_x2 = 122, size - 122
        card_h = 136 if count == 2 else 118
        gap = 34 if count == 2 else 22
        block_h = count * card_h + (count - 1) * gap
        start_y = area_top + (area_bottom - area_top - block_h) // 2

        f_badge = load_font(FONT_BOLD, 46 if count == 2 else 42)
        f_head = load_font(FONT_BOLD, 33 if count == 2 else 31)
        f_desc = load_font(FONT_REG, 24)

        for idx, (heading, desc) in enumerate(chosen):
            accent = CYAN if idx % 2 == 0 else ORANGE
            marker = chr(ord("A") + idx) if layout == "poll" else str(idx + 1)
            y1 = start_y + idx * (card_h + gap)
            y2 = y1 + card_h
            draw.rounded_rectangle(
                (card_x1, y1, card_x2, y2),
                radius=22,
                fill=CARD_BG,
                outline=(*accent, 185),
                width=3,
            )
            draw.rounded_rectangle(
                (card_x1 + 14, y1 + 18, card_x1 + 24, y2 - 18),
                radius=5,
                fill=(*accent, 255),
            )
            bcx = card_x1 + 80
            bcy = (y1 + y2) // 2
            br = 38 if count == 2 else 34
            draw.ellipse((bcx - br, bcy - br, bcx + br, bcy + br), fill=(*accent, 255))
            draw.text((bcx, bcy + 1), marker, font=f_badge, fill=(8, 14, 24), anchor="mm")

            tx = card_x1 + 140
            mid_y = (y1 + y2) // 2
            if desc:
                draw.text((tx, mid_y - 19), heading[:34], font=f_head, fill=WHITE, anchor="lm")
                draw.text((tx, mid_y + 22), desc[:46], font=f_desc, fill=MUTED, anchor="lm")
            else:
                draw.text((tx, mid_y), heading[:36], font=f_head, fill=WHITE, anchor="lm")

    else:
        # Debate / Hot take single hero card
        body_text = items[0][0] if items else subtitle
        sub_note = items[0][1] if (items and len(items[0]) > 1) else ""
        card_x1, card_x2 = 128, size - 128
        y1, y2 = 486, 824
        draw.rounded_rectangle(
            (card_x1, y1, card_x2, y2),
            radius=28,
            fill=CARD_BG,
            outline=(*CYAN, 200),
            width=3,
        )
        f_quote = load_font(FONT_BOLD, 42)
        f_note = load_font(FONT_REG, 27)
        lines = textwrap.wrap(body_text, width=26)[:4]
        total_h = len(lines) * 56
        cy = (y1 + y2 - (44 if sub_note else 0)) // 2 - total_h // 2 + 24
        for i, line in enumerate(lines):
            draw.text((size // 2, cy + i * 56), line, font=f_quote, fill=WHITE, anchor="mm")
        if sub_note:
            draw.text((size // 2, y2 - 48), sub_note[:50], font=f_note, fill=CYAN, anchor="mm")

    # Bottom CTA pill
    f_cta = load_font(FONT_BOLD, 29)
    cta_bbox = draw.textbbox((0, 0), cta, font=f_cta)
    cta_w = min(cta_bbox[2] - cta_bbox[0] + 80, size - 140)
    cta_h = 66
    cta_x = (size - cta_w) // 2
    cta_y = 898
    draw.rounded_rectangle(
        (cta_x, cta_y, cta_x + cta_w, cta_y + cta_h),
        radius=33,
        fill=(*ORANGE, 245),
    )
    draw.text((size // 2, cta_y + cta_h // 2 + 1), cta, font=f_cta, fill=(8, 14, 24), anchor="mm")

    result = Image.alpha_composite(bg, overlay).convert("RGB")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    result.save(out_path, format="JPEG", quality=94, optimize=True)


def _parse_items(raw: str) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for chunk in raw.split(";"):
        chunk = chunk.strip()
        if not chunk:
            continue
        if "|" in chunk:
            head, desc = chunk.split("|", 1)
            out.append((head.strip(), desc.strip()))
        else:
            out.append((chunk, ""))
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="Render 1080x1080 gaming Instagram cards")
    parser.add_argument("--bg", type=Path, default=DEFAULT_BG)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--json", type=Path, help="Optional JSON spec file")
    parser.add_argument("--layout", choices=["poll", "tips", "debate"], default="tips")
    parser.add_argument("--handle", default="@unicorn876999")
    parser.add_argument("--badge", default="")
    parser.add_argument("--title-top", default="GAMING")
    parser.add_argument("--title-accent", default="PRO TIPS")
    parser.add_argument("--subtitle", default="")
    parser.add_argument("--items", default="", help="Semicolon-separated items; use '|' between heading and desc")
    parser.add_argument("--cta", default="SAVE & COMMENT BELOW")
    args = parser.parse_args()

    if args.json:
        cfg = json.loads(args.json.read_text(encoding="utf-8"))
        items = [(str(x[0]), str(x[1]) if len(x) > 1 else "") for x in cfg.get("items", [])]
        render_card(
            bg_path=args.bg,
            out_path=args.out,
            layout=cfg.get("layout", "tips"),
            handle=cfg.get("handle", "@unicorn876999"),
            badge_text=cfg.get("badge", ""),
            title_top=cfg["title_top"],
            title_accent=cfg["title_accent"],
            subtitle=cfg.get("subtitle", ""),
            items=items,
            cta=cfg.get("cta", "COMMENT BELOW"),
        )
    else:
        render_card(
            bg_path=args.bg,
            out_path=args.out,
            layout=args.layout,
            handle=args.handle,
            badge_text=args.badge,
            title_top=args.title_top,
            title_accent=args.title_accent,
            subtitle=args.subtitle,
            items=_parse_items(args.items),
            cta=args.cta,
        )
    print(f"Rendered: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
