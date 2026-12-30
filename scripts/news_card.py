"""
뉴스 카드형 피드 영상 템플릿 (2026-10-26 사용자 요청: @swing.mag 게시물처럼 "하나는 매거진, 하나는 뉴스 매거진").
레퍼런스 구조 (9:16, 10초):
  · 0~8.5초: 위쪽 60%에 사진(아주 느린 줌) 또는 영상, 아래로 갈수록 검정으로 녹아듦
             아래 검정 위에 [작은 매체명] [굵은 흰 제목] [강조색 부제] [흰 셋째 줄], 오른쪽 위 로고
  · 8.5~10초: 마무리 — 사진 전체를 어둡게 + 로고 + "실시간 소식 받아보세요! / ○○ 팔로우하기!" + 분야 한 줄
캡션은 기사 본문(제목 한 줄 → 핵심 → 세부 → 의미)으로 따로 쓴다.

Usage:
  python3 scripts/news_card.py --template default --media photo.jpg \
      --title "숙박비 최대 7만원 할인" --sub "11월 8일까지 매일 오전 10시" --line3 "숙박세일 페스타 선착순 쿠폰" \
      --out data/news/2026-10-26/default.mp4
  (--media 에 mp4를 주면 위쪽에 그 영상을 깐다. --start 로 시작 지점)
  --aspect 4:5 --seconds 3 --no-outro → 1080x1350 피드 캐러셀용 3초 카드 (2026-10-29 사용자: 영상 1개는 릴스로 빠지니 캐러셀 게시물로 올린다)
"""
import argparse
import io
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont

sys.path.insert(0, str(Path(__file__).parent))
from card_style import (  # noqa: E402
    ACCENT_BRIGHT,
    ACCENT_PRIMARY,
    TEXT_BODY,
    TEXT_WHITE,
    draw_alpha,
    draw_inline_highlighted_line,
    draw_masthead_eyebrow,
    draw_tracked_text,
    make_circular_inset,
    make_cover_scrim,
    measure_text,
    render_soft_shadow_layer,
    strip_inline_markup,
    text_metrics_height,
)
from brand_config import find_bin, load_brand  # noqa: E402
from card_style import BOLD, HEAVY, text_line  # noqa: E402

FFMPEG = None  # 실행 시 find_bin("ffmpeg", "FFMPEG_BIN")로 탐색
W, H, FPS = 1080, 1920, 30
MEDIA_H = int(H * 0.60)
SERIF = "/System/Library/Fonts/Supplemental/Bodoni 72.ttc"

_B = load_brand()
_ACC = tuple(_B.get("accent_rgb", [108, 224, 232])) + (255,)
_ACC_B = tuple(_B.get("accent_bright_rgb", [134, 234, 242])) + (255,)
_DEFAULT_TPL = {
    "brand": _B["brand_name"].lower(),
    "brand_en": _B["brand_name"].upper(),
    "brand_ko": _B["display_name"],
    "handle": _B["handle"],
    "accent": _ACC,
    "accent_text": _ACC_B,
    "logo": (_B["brand_name"][:1] or "M").upper(),
    "outro": ["실시간 소식 받아보세요!", f"{_B['display_name']} 팔로우하기!"],
    "tagline": _B["tagline"],
}
TEMPLATES = {"default": _DEFAULT_TPL}


def tinted(text, size, color, font=HEAVY, squeeze=0.97):
    layer = text_line(text, size, font, squeeze=squeeze, tracking=-0.025)
    t = Image.new("RGBA", layer.size, color)
    t.putalpha(layer.split()[3])
    return t


def fit(text, size, color, max_w, font=HEAVY):
    l = tinted(text, size, color, font)
    if l.width > max_w:
        l = tinted(text, int(size * max_w / l.width), color, font)
    return l


def logo(tpl, height):
    if len(tpl["logo"]) == 1 and Path(SERIF).exists():
        f = ImageFont.truetype(SERIF, int(height * 1.25), index=2)
        im = Image.new("RGBA", (height * 2, height * 2), (0, 0, 0, 0))
        ImageDraw.Draw(im).text((height // 3, 0), tpl["logo"], font=f, fill=(255, 255, 255, 235))
        # 밝은 배경 사진에서도 보이게 옅은 그림자 (2026-11-04: 흰 배경 인물 사진에서 로고가 묻힘)
        sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
        sh.putalpha(im.getchannel("A").point(lambda v: v * 0.55).filter(ImageFilter.GaussianBlur(height // 14)))
        sh.alpha_composite(im)
        return sh.crop(sh.getbbox())
    l = tinted(tpl["logo"], int(height * 0.55), (255, 255, 255, 235), font=BOLD, squeeze=1)
    return l


def overlay_main(tpl, a):
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    # 사진 아래쪽을 검정으로 녹인다 + 아래 전체 검정
    grad = Image.new("L", (1, H), 0)
    top = int(MEDIA_H * 0.62)
    for y in range(H):
        v = 0 if y < top else 255 if y >= MEDIA_H else int(255 * ((y - top) / (MEDIA_H - top)) ** 1.2)
        grad.putpixel((0, y), v)
    black = Image.new("RGBA", (W, H), (0, 0, 0, 255))
    black.putalpha(grad.resize((W, H)))
    im.alpha_composite(black)

    left, maxw = int(W * 0.055), int(W * 0.89)
    brand = tinted(tpl["brand"], 36, (235, 235, 235, 255), font=BOLD, squeeze=1)
    title = fit(a.title, 118, (255, 255, 255, 255), maxw)
    sub = fit(a.sub, 74, tpl["accent"], maxw)
    l3 = fit(a.line3, 74, (255, 255, 255, 255), maxw) if a.line3 else None
    y = int(MEDIA_H * 0.80)
    for layer, gap in ((brand, 26), (title, 34), (sub, 18), (l3, 0)):
        if layer is None:
            continue
        im.alpha_composite(layer, (left, y))
        y += layer.height + gap
    lg = logo(tpl, 120)
    im.alpha_composite(lg, (W - lg.width - 60, 120))
    return im


def _fit_uniform_size(lines, base_size, min_size, max_w, role="ko_bold", tracking=-0.032):
    """모든 줄이 동일한 크기를 유지하도록 가장 긴 줄 기준으로 폰트 크기를 일괄 조정한다."""
    size = base_size
    while size > min_size:
        if all(measure_text(line, size, role=role, tracking=tracking) <= max_w for line in lines):
            return size
        size -= 2
    return min_size


def overlay_still(tpl, a):
    """1장 정지 이미지 — @offet.magazine 에디토리얼 커버 구조.
    상단 사진은 로고·외곽선 없이 깨끗하게 비워두고(인스타 우상단 슬라이드 아이콘과 충돌 방지),
    하단만 부드러운 암부 스크림 위에 좌측 정렬 제호 아이브로우 + 제목/부제를 얹는다."""
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    left = 74
    maxw = W - left * 2
    bottom_margin = 108

    rows = []
    if a.title:
        t_size = _fit_uniform_size([a.title], 78, 48, maxw, role="ko_bold", tracking=-0.032)
        rows.append((a.title, t_size, TEXT_WHITE, "ko_bold", -0.032, 20))
    if a.sub:
        s_size = _fit_uniform_size([a.sub], 46, 32, maxw, role="ko_semibold", tracking=-0.025)
        rows.append((a.sub, s_size, tpl.get("accent_text", tpl["accent"]), "ko_semibold", -0.025, 14))
    if a.line3:
        l3_size = _fit_uniform_size([a.line3], 42, 30, maxw, role="ko_medium", tracking=-0.022)
        rows.append((a.line3, l3_size, TEXT_BODY, "ko_medium", -0.022, 0))

    total_h = 0
    heights = []
    for idx, (_, sz, _, role, _, gap) in enumerate(rows):
        _, _, box_h = text_metrics_height(sz, role)
        heights.append(box_h)
        total_h += box_h + (gap if idx < len(rows) - 1 else 0)

    eyebrow_size = 24
    eyebrow_gap = 26
    eyebrow_h = int(eyebrow_size * 1.25)
    text_top_y = H - bottom_margin - total_h
    eyebrow_y = text_top_y - eyebrow_gap - eyebrow_h

    im.alpha_composite(make_cover_scrim(W, H, eyebrow_y))

    def _draw_all(d):
        cur_y = text_top_y
        for idx, (txt, sz, col, role, trk, gap) in enumerate(rows):
            draw_tracked_text(d, (left, cur_y), txt, sz, col, role=role, tracking=trk)
            cur_y += heights[idx] + (gap if idx < len(rows) - 1 else 0)

    im.alpha_composite(render_soft_shadow_layer((W, H), _draw_all, blur_radius=10.0, shadow_alpha=0.28, offset_y=4))
    draw_masthead_eyebrow(
        im,
        left,
        eyebrow_y,
        accent=tpl["accent"],
        brand_en=tpl.get("brand_en", tpl["brand"].upper()),
        brand_ko=tpl.get("brand_ko", ""),
        size=eyebrow_size,
    )
    return im


def outlined(text, size, color, stroke):
    """호환용 유틸(구 테두리 글씨). 신규 에디토리얼 커버에서는 사용하지 않는다."""
    layer = tinted(text, size, color, squeeze=0.96)
    pad = stroke * 2
    a = Image.new("L", (layer.width + pad * 2, layer.height + pad * 2), 0)
    a.paste(layer.getchannel("A"), (pad, pad))
    edge = a
    step = 9
    for _ in range(max(1, round(stroke / (step // 2)))):
        edge = edge.filter(ImageFilter.MaxFilter(step))
    out = Image.new("RGBA", a.size, (0, 0, 0, 0))
    sh = Image.new("RGBA", a.size, (0, 0, 0, 0))
    sh.putalpha(edge.point(lambda v: int(v * 0.55)).filter(ImageFilter.GaussianBlur(stroke * 0.6)))
    out.alpha_composite(sh, (0, 0))
    blk = Image.new("RGBA", a.size, (0, 0, 0, 0))
    blk.putalpha(edge)
    out.alpha_composite(blk)
    out.alpha_composite(layer, (pad, pad))
    return out


def _draw_cover_tag_pill(im, right_edge, center_y, tag_text, accent):
    """아이브로우 우측에 놓이는 소형 이슈/카테고리 태그 필(예: '연예 근황', '화제 발언')."""
    font_size = 21
    tw = measure_text(tag_text, font_size, role="ko_semibold", tracking=-0.01)
    _, _, box_h = text_metrics_height(font_size, "ko_semibold")
    pill_w = int(round(tw)) + 32
    pill_h = 36
    px = right_edge - pill_w
    py = int(round(center_y - pill_h / 2))

    def _paint(d):
        d.rounded_rectangle(
            [px, py, px + pill_w, py + pill_h],
            radius=pill_h // 2,
            fill=(accent[0], accent[1], accent[2], 34),
            outline=(accent[0], accent[1], accent[2], 125),
            width=1,
        )
        draw_tracked_text(
            d,
            (px + 16, py + (pill_h - box_h) / 2 - 1),
            tag_text,
            font_size,
            ACCENT_BRIGHT,
            role="ko_semibold",
            tracking=-0.01,
        )

    draw_alpha(im, _paint)


def _draw_cover_swipe_cta(im, left, right_edge, top_y, swipe_text, accent):
    """커버 최하단 스와이프 유도 바(좌측 핸들 + 우측 넘겨보기 필 CTA)."""
    def _paint(d):
        d.rectangle([left, top_y, right_edge, top_y + 1], fill=(255, 255, 255, 34))

        row_y = top_y + 18
        handle = _B["handle"]
        draw_tracked_text(d, (left, row_y + 6), handle, 21, (255, 255, 255, 130), role="en_medium", tracking=0.02)

        font_size = 22
        tw = measure_text(swipe_text, font_size, role="ko_semibold", tracking=-0.01)
        _, _, box_h = text_metrics_height(font_size, "ko_semibold")
        arrow_gap = 26
        pill_w = int(round(tw)) + 34 + arrow_gap
        pill_h = 40
        px = right_edge - pill_w
        py = row_y

        d.rounded_rectangle(
            [px, py, px + pill_w, py + pill_h],
            radius=pill_h // 2,
            fill=(255, 255, 255, 26),
            outline=(255, 255, 255, 70),
            width=1,
        )
        draw_tracked_text(
            d,
            (px + 18, py + (pill_h - box_h) / 2 - 1),
            swipe_text,
            font_size,
            (255, 255, 255, 238),
            role="ko_semibold",
            tracking=-0.01,
        )
        # 벡터 화살표 (→)
        ax = px + pill_w - 22
        ay = py + pill_h / 2
        d.line([(ax - 7, ay), (ax + 5, ay)], fill=accent, width=3)
        d.line([(ax, ay - 5), (ax + 5, ay)], fill=accent, width=3)
        d.line([(ax, ay + 5), (ax + 5, ay)], fill=accent, width=3)

    draw_alpha(im, _paint)


def overlay_big(tpl, a):
    """@offet.magazine 감성의 에디토리얼 2~3줄 커버 (--still --big "줄1|줄2|줄3").
    - 두꺼운 검은 외곽선과 가운데 정렬 대신, 벨벳 하단 스크림 위 깔끔한 좌측 정렬 볼드 타이포그래피.
    - 모든 줄의 크기를 통일하고 베이스라인을 고정해 매거진 표지 같은 조판 완성도를 확보.
    - 고CTA 옵션 지원: 인라인 [키워드] 하이라이트, --tag 카테고리 배지, --swipe 넘겨보기 CTA, --inset 원형 PiP."""
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    lines = [x.strip() for x in a.big.split("|") if x.strip()][:3]
    if not lines:
        return im

    left = 74
    right_edge = W - left
    maxw = W - left * 2
    has_swipe = bool(getattr(a, "swipe", ""))
    bottom_margin = 144 if has_swipe else 110
    role = "ko_bold"
    tracking = -0.032

    plain_lines = [strip_inline_markup(x) for x in lines]
    base_size = 88 if len(lines) <= 2 else 82
    size = _fit_uniform_size(plain_lines, base_size, 50, maxw, role=role, tracking=tracking)
    _, _, box_h = text_metrics_height(size, role)
    line_step = int(round(size * 1.26))
    block_h = line_step * (len(lines) - 1) + box_h

    eyebrow_size = 24
    eyebrow_gap = 26
    eyebrow_h = int(eyebrow_size * 1.25)
    text_top_y = H - bottom_margin - block_h
    eyebrow_y = text_top_y - eyebrow_gap - eyebrow_h

    im.alpha_composite(make_cover_scrim(W, H, eyebrow_y))

    # 선택적 원형 인셋(PiP) 맥락 컷 — 인물 반대편 위쪽에 배치해 호기심·정보량 강화
    inset_path = getattr(a, "inset", "")
    if inset_path and Path(inset_path).exists():
        pip = make_circular_inset(inset_path, diameter=236, border=7)
        side = getattr(a, "inset_side", "right")
        px = (right_edge - pip.width + 12) if side == "right" else (left - 12)
        py = max(56, eyebrow_y - pip.height - 16)
        im.alpha_composite(pip, (px, py))

    accent_col = tpl.get("accent_text", tpl["accent"])
    underline_col = (tpl["accent"][0], tpl["accent"][1], tpl["accent"][2], 195)

    def _draw_headline(d):
        cur_y = text_top_y
        for idx, line in enumerate(lines):
            if "[" in line and "]" in line:
                draw_inline_highlighted_line(
                    d,
                    (left, cur_y),
                    line,
                    size,
                    base_color=TEXT_WHITE,
                    accent_color=accent_col,
                    role=role,
                    tracking=tracking,
                    underline_color=underline_col,
                )
            else:
                col = accent_col if a.accent_line == idx + 1 else TEXT_WHITE
                draw_tracked_text(d, (left, cur_y), line, size, col, role=role, tracking=tracking)
            cur_y += line_step

    im.alpha_composite(render_soft_shadow_layer((W, H), _draw_headline, blur_radius=12.0, shadow_alpha=0.28, offset_y=4))
    draw_masthead_eyebrow(
        im,
        left,
        eyebrow_y,
        accent=tpl["accent"],
        brand_en=tpl.get("brand_en", tpl["brand"].upper()),
        brand_ko=tpl.get("brand_ko", ""),
        size=eyebrow_size,
    )
    tag_text = getattr(a, "tag", "")
    if tag_text:
        _draw_cover_tag_pill(im, right_edge, eyebrow_y + eyebrow_h / 2 - 1, tag_text, tpl["accent"])
    if has_swipe:
        _draw_cover_swipe_cta(im, left, right_edge, H - 108, a.swipe, tpl["accent"])
    return im


def overlay_outro(tpl):
    im = Image.new("RGBA", (W, H), (0, 0, 0, 150))
    lg = logo(tpl, 300)
    y = int(H * 0.30)
    im.alpha_composite(lg, ((W - lg.width) // 2, y))
    y += lg.height + 90
    for line in tpl["outro"]:
        l = tinted(line, 78, (255, 255, 255, 255))
        im.alpha_composite(l, ((W - l.width) // 2, y))
        y += l.height + 26
    tag = tinted(tpl["tagline"], 40, (255, 255, 255, 230), font=BOLD, squeeze=1)
    im.alpha_composite(tag, ((W - tag.width) // 2, y + 24))
    return im


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--template", choices=TEMPLATES, default="default")
    ap.add_argument("--media", required=True)
    ap.add_argument("--start", type=float, default=0.0)
    ap.add_argument("--cx", type=float, default=0.5)
    # --still 에서 세로 위치 (0=위, 1=아래). 인물은 머리가 잘리지 않게 위쪽(기본 0.15)
    ap.add_argument("--cy", type=float, default=0.15)
    ap.add_argument("--title", default="")
    ap.add_argument("--sub", default="")
    ap.add_argument("--line3", default="")
    ap.add_argument("--seconds", type=float, default=10.0)
    ap.add_argument("--aspect", choices=("9:16", "4:5"), default="9:16")
    # 캐러셀 첫 장은 3초 정지 카드면 충분 (2026-10-29 사용자: "1~3초 정도면") — 마무리 화면 없이 반복 재생
    ap.add_argument("--no-outro", action="store_true")
    # 2026-11-17 사용자 "카드뉴스 1번째 이미지는 움직이는거 하지말자" — 영상 대신 정지 이미지(jpg) 한 장
    ap.add_argument("--still", action="store_true")
    # 큰 글씨 표지: "줄1|줄2|줄3" (2026-11-20). [강조] 마크업으로 인라인 키워드 하이라이트 가능
    ap.add_argument("--big", default="")
    ap.add_argument("--accent-line", type=int, default=0, help="청록으로 칠할 줄 번호(1~3), 0이면 모두 흰색")
    ap.add_argument("--tag", default="", help="표지 아이브로우 우측 이슈 카테고리 배지(예: 연예 근황, 화제 발언)")
    ap.add_argument("--swipe", default="", help="표지 하단 스와이프 CTA 문구(예: 4장 요약 넘겨보기)")
    ap.add_argument("--inset", default="", help="표지 보조 맥락 원형 인셋(PiP) 이미지 경로")
    ap.add_argument("--inset-side", choices=("left", "right"), default="right", help="원형 인셋 위치")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    global H, MEDIA_H
    if a.aspect == "4:5":
        H = 1350
        MEDIA_H = int(H * 0.60)
    tpl = TEMPLATES[a.template]
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    body, total = (a.seconds, a.seconds) if a.no_outro else (a.seconds - 1.5, a.seconds)

    media = Path(a.media)
    if a.still:
        if media.suffix.lower() in (".mp4", ".mov"):
            png = subprocess.run([FFMPEG, "-v", "error", "-ss", str(a.start), "-i", str(media), "-frames:v", "1",
                                  "-f", "image2pipe", "-vcodec", "png", "-"], capture_output=True, check=True).stdout
            src_im = Image.open(io.BytesIO(png)).convert("RGB")
        else:
            src_im = Image.open(media).convert("RGB")
        # 사진을 4:5 전체에 꽉 채운다 (portrait_fit.py --still 로 미리 자른 1080x1350을 주면 그대로)
        r = max(W / src_im.width, H / src_im.height)
        src_im = src_im.resize((round(src_im.width * r), round(src_im.height * r)), Image.LANCZOS)
        x = int(min(max(a.cx * src_im.width - W / 2, 0), src_im.width - W))
        y = int((src_im.height - H) * min(max(a.cy, 0), 1))
        cropped = src_im.crop((x, y, x + W, y + H))
        # 기존 0.6 저채도 대신 @offet.magazine처럼 피부톤을 살린 에디토리얼 톤 보정
        graded = ImageEnhance.Color(cropped).enhance(0.96)
        graded = ImageEnhance.Contrast(graded).enhance(1.06)
        graded = ImageEnhance.Sharpness(graded).enhance(1.05)
        canvas = graded.convert("RGBA")
        if a.big:
            canvas.alpha_composite(overlay_big(tpl, a))
        else:
            canvas.alpha_composite(overlay_still(tpl, a))
        still = out.with_suffix(".jpg")
        canvas.convert("RGB").save(still, quality=95)
        print(f"뉴스 카드 이미지: {still}")
        return
    main_png, outro_png = out.with_suffix(".main.png"), out.with_suffix(".outro.png")
    overlay_main(tpl, a).save(main_png)
    overlay_outro(tpl).save(outro_png)
    if media.suffix.lower() in (".mp4", ".mov"):
        src = ["-ss", str(a.start), "-t", str(total + 0.5), "-i", str(media)]
        # 위쪽 영역(MEDIA_H)을 채우게 가운데를 잘라 깐다. 마무리 구간은 전체 화면으로
        top = f"[0:v]scale={W}:-2,crop={W}:{MEDIA_H}:0:(ih-{MEDIA_H})/2*0.6,fps={FPS},setsar=1[top]"
        full = f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps={FPS},setsar=1,boxblur=2[full]"
        # 영상이 짧으면 마지막 장면을 늘려 10초를 채운다
        split = f"[0:v]tpad=stop_mode=clone:stop_duration={total},split=2[a0][b0];" + top.replace("[0:v]", "[a0]") + ";" + full.replace("[0:v]", "[b0]")
    else:
        src = ["-loop", "1", "-t", str(total + 0.5), "-i", str(media)]
        # 아주 느린 줌(8초에 4%) — 레퍼런스처럼 거의 정지
        z = f"zoompan=z='1+0.04*on/{int(total * FPS)}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d=1:s={W}x{MEDIA_H}:fps={FPS}"
        split = (f"[0:v]split=2[a0][b0];[a0]scale={W * 3}:{MEDIA_H * 3}:force_original_aspect_ratio=increase,"
                 f"crop={W * 3}:{MEDIA_H * 3},{z},setsar=1[top];"
                 f"[b0]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps={FPS},setsar=1,trim=duration={total},boxblur=2[full]")
    graph = (f"{split};color=black:s={W}x{H}:r={FPS}:d={total}[bg];[bg][top]overlay=0:0:shortest=1[base];"
             f"[base][full]overlay=0:0:enable='gte(t,{body})'[mid];"
             f"[mid][1:v]overlay=0:0:enable='lt(t,{body})'[m2];[m2][2:v]overlay=0:0:enable='gte(t,{body})',"
             f"trim=duration={total},format=yuv420p[v]")
    subprocess.run([find_bin("ffmpeg", "FFMPEG_BIN"), "-y", "-loglevel", "error", *src, "-i", str(main_png), "-i", str(outro_png),
                    "-f", "lavfi", "-t", str(total), "-i", "anullsrc=r=48000:cl=stereo",
                    "-filter_complex", graph, "-map", "[v]", "-map", "3:a", "-c:v", "libx264", "-crf", "20",
                    "-c:a", "aac", "-shortest", "-movflags", "+faststart", str(out)], check=True)
    # 커버(그리드 섬네일)용 첫 화면
    subprocess.run([find_bin("ffmpeg", "FFMPEG_BIN"), "-y", "-loglevel", "error", "-ss", "0.5", "-i", str(out), "-frames:v", "1",
                    str(out.with_suffix(".cover.jpg"))], check=True)
    print(f"뉴스 카드 영상: {out} ({total:.0f}s) + 커버 {out.with_suffix('.cover.jpg').name}")


if __name__ == "__main__":
    main()
