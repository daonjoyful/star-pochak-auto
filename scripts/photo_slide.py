"""
star.pochak 전용 에디토리얼 포토 슬라이드 카드 (4:5, 1080x1350).
@offet.magazine의 '중간 장 현장 사진 + 출처 표기' 강점을
star.pochak 고유 웜 아이보리 페이퍼 질감 + 스포트라이트 골드 포인트로 재해석한다.

Usage:
  python scripts/photo_slide.py \
      --media photo.jpg \
      --caption "34년차 절친 콤비의 여전한 티격태격 호흡" \
      --credit "사진 출처: SBS '틈만나면,'" \
      --page "2/5" \
      --out data/feed/2026-12-29/n4_p1.jpg
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

sys.path.insert(0, str(Path(__file__).parent))
from brand_config import load_brand  # noqa: E402
from card_style import (  # noqa: E402
    draw_alpha,
    draw_tracked_text,
    measure_text,
    text_metrics_height,
    wrap_editorial_text,
)

_B = load_brand()
W, H = 1080, 1350
MARGIN_X = 76
CONTENT_W = W - MARGIN_X * 2

PAPER_BASE = (244, 241, 234)       # 따뜻한 웜 아이보리 매거진 용지
INK_DARK = (22, 24, 30, 255)
INK_MUTED = (108, 112, 122, 255)
INK_FAINT = (146, 150, 160, 255)
_acc = tuple(_B.get("accent_rgb", [255, 198, 92]))
GOLD_DEEP = (max(0, _acc[0] - 42), max(0, _acc[1] - 48), max(0, _acc[2] - 46), 255)
GOLD_ACCENT = (_acc[0], _acc[1], _acc[2], 255)


def make_warm_paper_canvas(w: int, h: int, seed: int = 2026) -> Image.Image:
    """미세 종이 섬유 질감 + 은은한 상단 크림 리프트가 있는 웜 아이보리 캔버스."""
    yy = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None]
    xx = np.linspace(0.0, 1.0, w, dtype=np.float32)[None, :]
    radial = np.clip(1.0 - np.sqrt((xx - 0.5) ** 2 * 0.7 + (yy - 0.15) ** 2 * 0.9), 0.0, 1.0) ** 1.6
    base = np.zeros((h, w, 3), dtype=np.float32)
    top_lift = (250, 247, 240)
    for c in range(3):
        base[:, :, c] = PAPER_BASE[c] + (top_lift[c] - PAPER_BASE[c]) * radial
    rng = np.random.default_rng(seed)
    grain = rng.normal(0.0, 3.2, size=(h, w, 1)).astype(np.float32)
    rgb = np.clip(base + grain, 0, 255).astype(np.uint8)
    return Image.fromarray(rgb).convert("RGBA")


def draw_four_point_star(draw: ImageDraw.ImageDraw, cx: float, cy: float, r: float, fill: tuple[int, int, int, int]) -> None:
    ir = r * 0.28
    pts = [
        (cx, cy - r), (cx + ir, cy - ir),
        (cx + r, cy), (cx + ir, cy + ir),
        (cx, cy + r), (cx - ir, cy + ir),
        (cx - r, cy), (cx - ir, cy - ir),
    ]
    draw.polygon(pts, fill=fill)


def paste_rounded_photo_with_shadow(canvas: Image.Image, photo: Image.Image, box_x: int, box_y: int, box_w: int, box_h: int, radius: int = 22) -> tuple[int, int, int, int]:
    """사진 원본 비율을 해치지 않고 영역 안에 맞춤 배치 + 부드러운 종이 위 드롭 섀도우."""
    pw, ph = photo.size
    scale = min(box_w / pw, box_h / ph)
    nw, nh = max(1, int(round(pw * scale))), max(1, int(round(ph * scale)))
    resized = photo.resize((nw, nh), Image.LANCZOS).convert("RGBA")

    px = box_x + (box_w - nw) // 2
    py = box_y + (box_h - nh) // 2

    # 부드러운 그림자
    sh_layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    sh_d = ImageDraw.Draw(sh_layer)
    sh_d.rounded_rectangle([px, py + 12, px + nw, py + nh + 12], radius=radius, fill=(20, 22, 28, 34))
    sh_layer = sh_layer.filter(ImageFilter.GaussianBlur(18))
    canvas.alpha_composite(sh_layer)

    # 둥근 모서리 마스크 + 얇은 보더
    mask = Image.new("L", (nw, nh), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, nw - 1, nh - 1], radius=radius, fill=255)
    rounded = Image.new("RGBA", (nw, nh), (0, 0, 0, 0))
    rounded.paste(resized, (0, 0), mask)
    canvas.alpha_composite(rounded, (px, py))

    def _border(d: ImageDraw.ImageDraw) -> None:
        d.rounded_rectangle([px, py, px + nw - 1, py + nh - 1], radius=radius, outline=(22, 24, 30, 26), width=2)
    draw_alpha(canvas, _border)
    return px, py, nw, nh


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--media", required=True, help="원본 사진 경로")
    ap.add_argument("--caption", default="", help="사진 하단 한 줄 상황 설명 (선택)")
    ap.add_argument("--credit", default="", help="사진 출처 (예: 사진 출처: SBS '틈만나면,')")
    ap.add_argument("--label", default="", help="상단 우측 소형 태그 (선택)")
    ap.add_argument("--page", default="", help="페이지 표기 (예: 2/5)")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    im = make_warm_paper_canvas(W, H, seed=2026)

    # 1) 상단 미니멀 매거진 헤더 (✦ STAR_POCHAK 엔터 포착 + 페이지 번호)
    def _header(d: ImageDraw.ImageDraw) -> None:
        draw_four_point_star(d, MARGIN_X + 10, 82, 10, GOLD_DEEP)
        w_en = draw_tracked_text(d, (MARGIN_X + 28, 70), _B["brand_name"].upper(), 22, INK_DARK, role="en_bold", tracking=0.06)
        draw_tracked_text(d, (MARGIN_X + 28 + w_en + 12, 71), _B["display_name"], 20, INK_MUTED, role="ko_medium", tracking=-0.01)
        if a.page:
            pw = measure_text(a.page, 22, role="en_demibold", tracking=0.04)
            draw_tracked_text(d, (W - MARGIN_X - pw, 70), a.page, 22, INK_MUTED, role="en_demibold", tracking=0.04)
        d.rectangle([MARGIN_X, 112, W - MARGIN_X, 113], fill=(22, 24, 30, 22))
        d.rounded_rectangle([MARGIN_X, 111, MARGIN_X + 64, 114], radius=2, fill=GOLD_DEEP)
    draw_alpha(im, _header)

    # 2) 중앙 사진 배치 영역 (상단 여백 156 ~ 하단 캡션/출처 위)
    photo_top = 158
    photo_bottom = 1040 if a.caption else 1120
    src = Image.open(a.media).convert("RGB")
    px, py, nw, nh = paste_rounded_photo_with_shadow(im, src, MARGIN_X, photo_top, CONTENT_W, photo_bottom - photo_top, radius=24)

    # 3) 사진 바로 아래 한 줄 캡션 + 출처 표기
    cur_y = py + nh + 40
    if a.caption:
        cap_size = 34
        cap_lines = wrap_editorial_text(a.caption, cap_size, CONTENT_W - 40, role="ko_bold", tracking=-0.025)[:2]
        _, _, ch = text_metrics_height(cap_size, "ko_bold")
        step = int(round(cap_size * 1.32))

        def _cap(d: ImageDraw.ImageDraw) -> None:
            y = cur_y
            for line in cap_lines:
                lw = measure_text(line, cap_size, role="ko_bold", tracking=-0.025)
                draw_tracked_text(d, ((W - lw) / 2, y), line, cap_size, INK_DARK, role="ko_bold", tracking=-0.025)
                y += step
        draw_alpha(im, _cap)
        cur_y += step * len(cap_lines) + 12

    if a.credit:
        def _cred(d: ImageDraw.ImageDraw) -> None:
            cw = measure_text(a.credit, 23, role="ko_medium", tracking=-0.01)
            draw_tracked_text(d, ((W - cw) / 2, cur_y), a.credit, 23, INK_MUTED, role="ko_medium", tracking=-0.01)
        draw_alpha(im, _cred)

    # 4) 하단 미니멀 푸터
    def _footer(d: ImageDraw.ImageDraw) -> None:
        d.rectangle([MARGIN_X, H - 96, W - MARGIN_X, H - 95], fill=(22, 24, 30, 18))
        draw_tracked_text(d, (MARGIN_X, H - 72), _B["tagline"], 20, INK_FAINT, role="en_regular", tracking=0.02)
        hw = measure_text(_B["handle"], 21, role="en_demibold", tracking=0.01)
        draw_tracked_text(d, (W - MARGIN_X - hw, H - 73), _B["handle"], 21, INK_MUTED, role="en_demibold", tracking=0.01)
    draw_alpha(im, _footer)

    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    im.convert("RGB").save(out, quality=95)
    print(f"포토 슬라이드 카드: {out}")


if __name__ == "__main__":
    main()
