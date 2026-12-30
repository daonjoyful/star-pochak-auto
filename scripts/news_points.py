"""
매거진 캐러셀 본문 정리 카드 (4:5, 1080x1350) — @offet.magazine 에디토리얼 리뉴얼.
기존 CLI 인터페이스(--title, --point, --out, --label, --page, --cta) 100% 호환.

Usage:
  python3 scripts/news_points.py --title "은퇴설 대신 미국서 대세 근황" \
      --label "왜 중요한가" --page "2/4" \
      --point "국내 활동 뜸해 은퇴설 돌자 생존 신고" --point "..." \
      --out data/feed/<날짜>/n3_p1.jpg
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).parent))
from card_style import (  # noqa: E402
    ACCENT_BRIGHT,
    CTA_INK,
    CTA_PEARL,
    DIVIDER_SUBTLE,
    SURFACE_CARD,
    SURFACE_CARD_BORDER,
    TEXT_BODY,
    TEXT_FAINT,
    TEXT_MUTED,
    TEXT_WHITE,
    draw_alpha,
    draw_masthead_eyebrow,
    draw_tracked_text,
    make_editorial_canvas,
    make_monogram_badge,
    measure_text,
    text_metrics_height,
    wrap_editorial_text,
)
from brand_config import load_brand  # noqa: E402
from news_card import TEMPLATES  # noqa: E402

_B = load_brand()

W, H = 1080, 1350
MARGIN_X = 82
CONTENT_W = W - MARGIN_X * 2


def parse_page_fraction(page_str: str) -> tuple[int, int] | None:
    """'2/4' 같은 페이지 문자열에서 (현재, 전체) 정수를 추출한다."""
    m = re.match(r"^\s*(\d+)\s*/\s*(\d+)\s*$", page_str or "")
    if not m:
        return None
    cur, total = int(m.group(1)), int(m.group(2))
    if total <= 0 or cur <= 0:
        return None
    return min(cur, total), total


KO_UNITS = ("원", "억", "만", "천", "명", "개", "건", "회", "년", "월", "일", "위", "배", "등", "중", "때", "후", "전", "%")


def wrap_balanced_title(title: str, max_w: float, base_size: int = 68, min_size: int = 52) -> tuple[int, list[str]]:
    """제목이 2줄로 넘어갈 때 고아 단어나 '60만 / 원' 같은 단위 쪼개짐 없이 균형 줄바꿈한다."""
    role, tracking = "ko_bold", -0.03
    size = base_size
    lines = wrap_editorial_text(title, size, max_w, role=role, tracking=tracking)
    while len(lines) > 2 and size > min_size:
        size -= 4
        lines = wrap_editorial_text(title, size, max_w, role=role, tracking=tracking)

    if len(lines) == 2:
        words = title.split()
        w0 = measure_text(lines[0], size, role=role, tracking=tracking)
        w1 = measure_text(lines[1], size, role=role, tracking=tracking)
        if len(words) >= 3 and (len(lines[1]) <= 4 or w1 < w0 * 0.45):
            best_pair = None
            best_score = float("inf")
            for split_i in range(1, len(words)):
                left_s = " ".join(words[:split_i])
                right_s = " ".join(words[split_i:])
                lw = measure_text(left_s, size, role=role, tracking=tracking)
                rw = measure_text(right_s, size, role=role, tracking=tracking)
                if lw <= max_w and rw <= max_w:
                    score = abs(lw - rw)
                    # 숫자 뒤 한국어 단위('60만 / 원') 사이를 가르는 분할은 강하게 회피
                    first_right = words[split_i].rstrip(",.·…")
                    if first_right in KO_UNITS:
                        score += 420.0
                    # 쉼표·구분자 뒤 분할은 자연스러운 의미 단위이므로 가산점
                    if left_s.endswith((",", "·", "—", ":", "…")):
                        score *= 0.25
                    if score < best_score:
                        best_score = score
                        best_pair = [left_s, right_s]
            if best_pair:
                lines = best_pair

    return size, lines


def draw_header(im: Image.Image, tpl: dict, page_str: str) -> int:
    """상단 매거진 헤더(제호 아이브로우 + 페이지 카운터 + 세그먼트 진행 바)를 그린다."""
    accent = tpl["accent"]

    draw_masthead_eyebrow(
        im,
        MARGIN_X,
        70,
        accent=accent,
        brand_en=tpl.get("brand_en", _B["brand_name"].upper()),
        brand_ko=tpl.get("brand_ko", "매거진"),
        size=22,
    )

    frac = parse_page_fraction(page_str)
    bar_y = 120

    def _paint(draw: ImageDraw.ImageDraw) -> None:
        if frac:
            cur, total = frac
            cur_txt = f"{cur:02d}"
            rest_txt = f" / {total:02d}"
            w_cur = measure_text(cur_txt, 24, role="en_demibold", tracking=0.04)
            w_rest = measure_text(rest_txt, 24, role="en_medium", tracking=0.04)
            rx = W - MARGIN_X - (w_cur + w_rest)
            draw_tracked_text(draw, (rx, 70), cur_txt, 24, TEXT_WHITE, role="en_demibold", tracking=0.04)
            draw_tracked_text(draw, (rx + w_cur, 70), rest_txt, 24, TEXT_FAINT, role="en_medium", tracking=0.04)

            seg_gap = 10
            seg_w = (CONTENT_W - seg_gap * (total - 1)) / total
            for idx in range(total):
                sx = MARGIN_X + idx * (seg_w + seg_gap)
                col = accent if idx < cur else (255, 255, 255, 34)
                draw.rounded_rectangle([sx, bar_y, sx + seg_w, bar_y + 4], radius=2, fill=col)
        else:
            if page_str:
                w_p = measure_text(page_str, 24, role="en_medium", tracking=0.04)
                draw_tracked_text(draw, (W - MARGIN_X - w_p, 70), page_str, 24, TEXT_MUTED, role="en_medium", tracking=0.04)
            draw.rectangle([MARGIN_X, bar_y, W - MARGIN_X, bar_y + 1], fill=DIVIDER_SUBTLE)

    draw_alpha(im, _paint)
    return bar_y + 48


def draw_title_block(im: Image.Image, y: int, label: str, title: str, accent: tuple[int, int, int, int]) -> int:
    """카테고리 필(예: '왜 중요한가') + 에디토리얼 볼드 타이틀 + 포인트 디바이더."""
    if label:
        pill_font_size = 24
        tw = measure_text(label, pill_font_size, role="ko_semibold", tracking=-0.01)
        _, _, box_h = text_metrics_height(pill_font_size, "ko_semibold")
        pill_w = int(round(tw)) + 40
        pill_h = 44
        pill_bg = (accent[0], accent[1], accent[2], 28)
        pill_bd = (accent[0], accent[1], accent[2], 95)

        def _paint_pill(draw: ImageDraw.ImageDraw) -> None:
            draw.rounded_rectangle(
                [MARGIN_X, y, MARGIN_X + pill_w, y + pill_h],
                radius=pill_h // 2,
                fill=pill_bg,
                outline=pill_bd,
                width=1,
            )
            ty = y + (pill_h - box_h) / 2 - 1
            draw_tracked_text(draw, (MARGIN_X + 20, ty), label, pill_font_size, ACCENT_BRIGHT, role="ko_semibold", tracking=-0.01)

        draw_alpha(im, _paint_pill)
        y += pill_h + 26

    title_size, title_lines = wrap_balanced_title(title, CONTENT_W, base_size=68, min_size=52)
    _, _, title_box_h = text_metrics_height(title_size, "ko_bold")
    line_step = int(round(title_size * 1.26))

    draw = ImageDraw.Draw(im)
    for i, line in enumerate(title_lines):
        draw_tracked_text(draw, (MARGIN_X, y), line, title_size, TEXT_WHITE, role="ko_bold", tracking=-0.03)
        y += line_step if i < len(title_lines) - 1 else title_box_h

    y += 34

    def _paint_divider(draw_a: ImageDraw.ImageDraw) -> None:
        draw_a.rectangle([MARGIN_X, y + 1, W - MARGIN_X, y + 2], fill=(255, 255, 255, 28))
        draw_a.rounded_rectangle([MARGIN_X, y, MARGIN_X + 58, y + 3], radius=2, fill=accent)

    draw_alpha(im, _paint_divider)
    return y + 34


def draw_footer(im: Image.Image, tpl: dict) -> int:
    """하단 에디토리얼 푸터(태그라인 + {handle}). 상단 경계 y를 반환한다."""
    line_y = H - 104
    text_y = H - 76

    def _paint(draw: ImageDraw.ImageDraw) -> None:
        draw.rectangle([MARGIN_X, line_y, W - MARGIN_X, line_y + 1], fill=(255, 255, 255, 24))
        draw_tracked_text(draw, (MARGIN_X, text_y), tpl["tagline"], 22, TEXT_FAINT, role="en_regular", tracking=0.01)

        handle = _B["handle"]
        hw = measure_text(handle, 23, role="en_demibold", tracking=0.01)
        draw_tracked_text(draw, (W - MARGIN_X - hw, text_y - 1), handle, 23, (255, 255, 255, 180), role="en_demibold", tracking=0.01)

    draw_alpha(im, _paint)
    return line_y


def draw_arrow_icon(draw: ImageDraw.ImageDraw, cx: float, cy: float, radius: int, fg: tuple[int, int, int, int]) -> None:
    """CTA 버튼 우측의 미니멀 화살표(→)를 벡터 선으로 선명하게 그린다."""
    r = radius * 0.36
    w = 3
    draw.line([(cx - r, cy), (cx + r, cy)], fill=fg, width=w)
    draw.line([(cx + r * 0.15, cy - r * 0.8), (cx + r, cy)], fill=fg, width=w)
    draw.line([(cx + r * 0.15, cy + r * 0.8), (cx + r, cy)], fill=fg, width=w)


def draw_cta_card(im: Image.Image, cta_text: str, footer_top_y: int) -> int:
    """@offet.magazine 팔로우 필 카드에서 착안한 고대비 펄 화이트 CTA 카드."""
    badge_d = 58
    arrow_d = 46
    pad_x = 26
    pad_y = 24
    text_left_offset = pad_x + badge_d + 22
    text_right_reserve = pad_x + arrow_d + 20
    text_max_w = CONTENT_W - text_left_offset - text_right_reserve

    cta_size = 31
    # 1줄로 아슬아슬하게 넘치면 25px까지 부드럽게 줄여 '팔로우' 고아 줄바꿈을 방지
    while cta_size > 25 and measure_text(cta_text, cta_size, role="ko_bold", tracking=-0.025) > text_max_w:
        cta_size -= 1
    lines = wrap_editorial_text(cta_text, cta_size, text_max_w, role="ko_bold", tracking=-0.025)
    while len(lines) > 2 and cta_size > 22:
        cta_size -= 2
        lines = wrap_editorial_text(cta_text, cta_size, text_max_w, role="ko_bold", tracking=-0.025)

    _, _, line_h = text_metrics_height(cta_size, "ko_bold")
    line_step = int(round(cta_size * 1.28))
    show_sub = len(lines) == 1
    sub_size = 20
    _, _, sub_h = text_metrics_height(sub_size, "ko_medium")

    text_block_h = (line_h + 6 + sub_h) if show_sub else (line_step * (len(lines) - 1) + line_h)
    card_h = max(108, text_block_h + pad_y * 2)
    card_bottom = footer_top_y - 34
    card_top = card_bottom - card_h

    def _paint_card(draw: ImageDraw.ImageDraw) -> None:
        draw.rounded_rectangle(
            [MARGIN_X, card_top, MARGIN_X + CONTENT_W, card_bottom],
            radius=24,
            fill=CTA_PEARL,
        )
        ty = card_top + (card_h - text_block_h) / 2 - 1
        tx = MARGIN_X + text_left_offset
        for i, line in enumerate(lines):
            draw_tracked_text(draw, (tx, ty), line, cta_size, CTA_INK, role="ko_bold", tracking=-0.025)
            ty += line_step if i < len(lines) - 1 else line_h
        if show_sub:
            draw_tracked_text(
                draw,
                (tx, ty + 6),
                f"{_B['handle']}  ·  {_B['footer_cta']}",
                sub_size,
                (92, 100, 114, 255),
                role="ko_medium",
                tracking=-0.01,
            )

        ax = MARGIN_X + CONTENT_W - pad_x - arrow_d
        ay = card_top + (card_h - arrow_d) // 2
        draw.ellipse([ax, ay, ax + arrow_d, ay + arrow_d], fill=CTA_INK)
        draw_arrow_icon(draw, ax + arrow_d / 2, ay + arrow_d / 2, arrow_d // 2, ACCENT_BRIGHT)

    draw_alpha(im, _paint_card)
    badge = make_monogram_badge(badge_d, CTA_INK, TEXT_WHITE)
    im.alpha_composite(badge, (MARGIN_X + pad_x, card_top + (card_h - badge_d) // 2))
    return card_top


def layout_points(points: list[str], available_h: int) -> tuple[dict, list[tuple[list[str], int]]]:
    """포인트 개수·길이에 맞춰 오버플로 없이 가장 여유로운 카드 밀도를 자동 선택한다."""
    tiers = [
        {"font_size": 40, "pad_y": 32, "gap": 20, "line_mult": 1.38, "num_size": 26},
        {"font_size": 37, "pad_y": 26, "gap": 16, "line_mult": 1.35, "num_size": 25},
        {"font_size": 34, "pad_y": 21, "gap": 13, "line_mult": 1.32, "num_size": 24},
        {"font_size": 30, "pad_y": 17, "gap": 10, "line_mult": 1.28, "num_size": 22},
    ]
    text_max_w = CONTENT_W - 118 - 32
    chosen_tier = tiers[-1]
    chosen_measured = []

    for tier in tiers:
        sz = tier["font_size"]
        _, _, box_h = text_metrics_height(sz, "ko_medium")
        step = int(round(sz * tier["line_mult"]))
        measured = []
        total_h = 0
        for idx, pt in enumerate(points):
            lines = wrap_editorial_text(pt, sz, text_max_w, role="ko_medium", tracking=-0.02)
            text_h = step * (len(lines) - 1) + box_h
            card_h = text_h + tier["pad_y"] * 2
            measured.append((lines, card_h))
            total_h += card_h + (tier["gap"] if idx < len(points) - 1 else 0)
        chosen_tier = tier
        chosen_measured = measured
        if total_h <= available_h:
            break

    return chosen_tier, chosen_measured


def draw_point_cards(
    im: Image.Image,
    points: list[str],
    body_top: int,
    body_bottom: int,
    accent: tuple[int, int, int, int],
) -> int:
    """구조화된 다크 글래스 포인트 카드를 광학 중심에 맞춰 렌더링한다."""
    available_h = max(120, body_bottom - body_top)
    tier, measured = layout_points(points, available_h)

    sz = tier["font_size"]
    pad_y = tier["pad_y"]
    gap = tier["gap"]
    num_size = tier["num_size"]
    _, _, box_h = text_metrics_height(sz, "ko_medium")
    _, _, num_h = text_metrics_height(num_size, "en_demibold")
    step = int(round(sz * tier["line_mult"]))

    total_h = sum(ch for _, ch in measured) + gap * max(0, len(measured) - 1)
    # 여백이 남을 때 위쪽으로 쏠리지 않게 상단 34% 광학 여백 배치
    slack = max(0, available_h - total_h)
    y = body_top + int(slack * 0.34)

    for idx, (lines, card_h) in enumerate(measured, start=1):
        card_y = y
        text_y = card_y + pad_y
        num_y = text_y + max(0, (box_h - num_h) // 2) + 1
        div_x = MARGIN_X + 92

        def _paint_row(draw_a: ImageDraw.ImageDraw, cy=card_y, ch=card_h, ty=text_y, ny=num_y, ls=lines, n=idx) -> None:
            draw_a.rounded_rectangle(
                [MARGIN_X, cy, MARGIN_X + CONTENT_W, cy + ch],
                radius=22,
                fill=SURFACE_CARD,
                outline=SURFACE_CARD_BORDER,
                width=1,
            )
            draw_tracked_text(draw_a, (MARGIN_X + 32, ny), f"{n:02d}", num_size, accent, role="en_demibold", tracking=0.04)
            draw_a.rectangle([div_x, cy + pad_y + 4, div_x + 1, cy + ch - pad_y - 4], fill=(255, 255, 255, 32))
            cur_ty = ty
            for li, line in enumerate(ls):
                draw_tracked_text(draw_a, (MARGIN_X + 118, cur_ty), line, sz, TEXT_BODY, role="ko_medium", tracking=-0.02)
                cur_ty += step if li < len(ls) - 1 else box_h

        draw_alpha(im, _paint_row)
        y += card_h + (gap if idx < len(measured) else 0)

    return y


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--title", required=True)
    ap.add_argument("--point", action="append", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--label", default="핵심 정리")
    ap.add_argument("--page", default="")
    ap.add_argument("--cta", default="")
    a = ap.parse_args()

    tpl = TEMPLATES["default"]
    accent = tpl["accent"]

    im = make_editorial_canvas(W, H)
    y = draw_header(im, tpl, a.page)
    body_top = draw_title_block(im, y, a.label, a.title, accent)
    footer_top = draw_footer(im, tpl)

    if a.cta:
        cta_top = draw_cta_card(im, a.cta, footer_top)
        body_bottom = cta_top - 30
    else:
        body_bottom = footer_top - 38

    final_y = draw_point_cards(im, a.point, body_top, body_bottom, accent)
    if final_y > body_bottom + 4:
        print(f"⚠️ 글이 아래 영역과 근접/겹침 (y={final_y}, limit={body_bottom}) — 항목을 줄이거나 짧게")

    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    im.convert("RGB").save(out, quality=95)
    print(f"핵심 정리 카드: {out}")


if __name__ == "__main__":
    main()
