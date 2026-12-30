"""
star.pochak 전용 팔로우 버튼형 시그니처 엔딩 카드 (4:5, 1080x1350).
@offet.magazine의 직관적인 '종이 질감 + 로고 + [@handle 팔로우👆] 버튼' 구조를
star.pochak 고유 딥 옵시디언 × 스포트라이트 골드 × 웜 아이보리 카드 조합으로 구현한다.

Usage:
  python scripts/ending_card.py --out data/feed/2026-12-29/n4_p4.jpg \
      [--sub "가장 빠르고 확실한 연예계 이슈를|엔터 포착만의 시선으로 기록합니다."]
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
    make_monogram_badge,
    measure_text,
    text_metrics_height,
)

_B = load_brand()
W, H = 1080, 1350
_acc = tuple(_B.get("accent_rgb", [255, 198, 92]))
GOLD = (_acc[0], _acc[1], _acc[2], 255)
GOLD_BRIGHT = (min(255, _acc[0] + 20), min(255, _acc[1] + 22), min(255, _acc[2] + 40), 255)
INK = (16, 18, 24, 255)


def make_champagne_paper_canvas(w: int, h: int, seed: int = 1229) -> Image.Image:
    """star.pochak 시그니처 웜 샴페인-골드 종이 질감 배경 (오프엣의 라벤더와 명확히 차별화)."""
    yy = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None]
    xx = np.linspace(0.0, 1.0, w, dtype=np.float32)[None, :]
    spot = np.exp(-((xx - 0.5) ** 2 / 0.28 + (yy - 0.34) ** 2 / 0.22))
    base = np.zeros((h, w, 3), dtype=np.float32)
    # 웜 샌드-아이보리 베이스에 중앙 부드러운 골드 스포트라이트
    bg_c = (236, 229, 214)
    hi_c = (252, 246, 232)
    for c in range(3):
        base[:, :, c] = bg_c[c] + (hi_c[c] - bg_c[c]) * spot
    rng = np.random.default_rng(seed)
    grain = rng.normal(0.0, 4.0, size=(h, w, 1)).astype(np.float32)
    rgb = np.clip(base + grain, 0, 255).astype(np.uint8)
    return Image.fromarray(rgb).convert("RGBA")


def draw_star(draw: ImageDraw.ImageDraw, cx: float, cy: float, r: float, fill: tuple[int, int, int, int]) -> None:
    ir = r * 0.26
    pts = [
        (cx, cy - r), (cx + ir, cy - ir),
        (cx + r, cy), (cx + ir, cy + ir),
        (cx, cy + r), (cx - ir, cy + ir),
        (cx - r, cy), (cx - ir, cy - ir),
    ]
    draw.polygon(pts, fill=fill)


def draw_cursor_icon(draw: ImageDraw.ImageDraw, x: int, y: int) -> None:
    """클릭 유도 화살표 커서 + 골드 반짝이 선."""
    # 클릭 반짝임 선 3개 (딥차콜 버튼 위에서도 선명한 스포트라이트 골드)
    for dx1, dy1, dx2, dy2 in [(-14, -12, -24, -22), (0, -16, 0, -28), (14, -12, 24, -22)]:
        draw.line([(x + dx1, y + dy1), (x + dx2, y + dy2)], fill=GOLD_BRIGHT, width=4)
    # 흰색 커서 외곽 + 검정 테두리
    poly = [
        (x, y),
        (x + 2, y + 54),
        (x + 16, y + 40),
        (x + 28, y + 60),
        (x + 39, y + 54),
        (x + 27, y + 34),
        (x + 46, y + 32),
    ]
    draw.polygon(poly, fill=(255, 255, 255, 255), outline=INK, width=4)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sub", default="가장 빠르고 확실한 연예계 이슈를|엔터 포착만의 시선으로 기록합니다.")
    ap.add_argument("--question", default="", help="하단 가벼운 댓글 유도 한 줄 (선택)")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    im = make_champagne_paper_canvas(W, H)

    # 1) 상단 시그니처 4각 스포트라이트 별 엠블럼
    def _top_emblem(d: ImageDraw.ImageDraw) -> None:
        draw_star(d, W / 2, 310, 34, (198, 144, 42, 255))
        draw_star(d, W / 2 - 54, 326, 11, (198, 144, 42, 165))
        draw_star(d, W / 2 + 54, 294, 11, (198, 144, 42, 165))
    draw_alpha(im, _top_emblem)

    # 2) 대형 매거진 워드마크 (STAR POCHAK) + 한글 부제
    wordmark = _B["brand_name"].replace("_", " ").upper()
    wm_size = 98
    wm_w = measure_text(wordmark, wm_size, role="serif_bold", tracking=0.04)
    if wm_w > W - 160:
        wm_size = int(wm_size * (W - 160) / wm_w)
        wm_w = measure_text(wordmark, wm_size, role="serif_bold", tracking=0.04)

    sub_lines = [x.strip() for x in a.sub.split("|") if x.strip()][:2]

    def _brand_text(d: ImageDraw.ImageDraw) -> None:
        draw_tracked_text(d, ((W - wm_w) / 2, 392), wordmark, wm_size, INK, role="serif_bold", tracking=0.04)
        ko_lbl = f"{_B['display_name']}  ·  {_B['tagline']}"
        kw = measure_text(ko_lbl, 25, role="ko_semibold", tracking=0.02)
        draw_tracked_text(d, ((W - kw) / 2, 520), ko_lbl, 25, (148, 108, 34, 255), role="ko_semibold", tracking=0.02)

        y = 602
        for line in sub_lines:
            lw = measure_text(line, 34, role="ko_bold", tracking=-0.02)
            draw_tracked_text(d, ((W - lw) / 2, y), line, 34, (36, 39, 48, 255), role="ko_bold", tracking=-0.02)
            y += 50
    draw_alpha(im, _brand_text)

    # 3) 중앙 팔로우 필 카드 (화이트 펄 카드 + 원형 모노그램 배지 + @star.pochak + 골드 [팔로우] 버튼 + 커서)
    card_w, card_h = 840, 174
    card_x = (W - card_w) // 2
    card_y = 772

    sh = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle([card_x, card_y + 14, card_x + card_w, card_y + card_h + 14], radius=38, fill=(24, 22, 18, 38))
    im.alpha_composite(sh.filter(ImageFilter.GaussianBlur(22)))

    def _follow_card(d: ImageDraw.ImageDraw) -> None:
        d.rounded_rectangle([card_x, card_y, card_x + card_w, card_y + card_h], radius=38, fill=(255, 255, 255, 250), outline=(22, 24, 30, 18), width=2)

        # 핸들 텍스트
        hx = card_x + 168
        _, _, hh = text_metrics_height(38, "en_bold")
        draw_tracked_text(d, (hx, card_y + (card_h - hh) / 2 - 2), _B["handle"], 38, INK, role="en_bold", tracking=-0.01)

        # 우측 시그니처 딥차콜 + 골드 텍스트 [ 팔로우 ] 버튼 (오프엣의 파란 버튼과 차별화된 star.pochak 고유 컬러!)
        btn_w, btn_h = 228, 90
        btn_x = card_x + card_w - btn_w - 36
        btn_y = card_y + (card_h - btn_h) // 2
        d.rounded_rectangle([btn_x, btn_y, btn_x + btn_w, btn_y + btn_h], radius=24, fill=INK)
        fw = measure_text("팔로우", 34, role="ko_bold", tracking=-0.01)
        _, _, fh = text_metrics_height(34, "ko_bold")
        draw_tracked_text(d, (btn_x + (btn_w - fw) / 2, btn_y + (btn_h - fh) / 2 - 2), "팔로우", 34, GOLD_BRIGHT, role="ko_bold", tracking=-0.01)

        # 클릭 커서 아이콘
        draw_cursor_icon(d, btn_x + btn_w - 32, btn_y + btn_h - 30)

    draw_alpha(im, _follow_card)

    badge_d = 104
    badge = make_monogram_badge(badge_d, INK, GOLD_BRIGHT)
    im.alpha_composite(badge, (card_x + 38, card_y + (card_h - badge_d) // 2))

    # 4) 하단 저장/댓글 유도 한 줄
    foot_txt = a.question or f"매일 2번 연예·이슈 핵심만 포착  ·  {_B['footer_cta']}"
    def _bottom(d: ImageDraw.ImageDraw) -> None:
        fw = measure_text(foot_txt, 25, role="ko_medium", tracking=-0.015)
        draw_tracked_text(d, ((W - fw) / 2, 1020), foot_txt, 25, (108, 98, 80, 255), role="ko_medium", tracking=-0.015)
    draw_alpha(im, _bottom)

    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    im.convert("RGB").save(out, quality=95)
    print(f"시그니처 엔딩 카드: {out}")


if __name__ == "__main__":
    main()
