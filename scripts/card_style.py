"""
인스타그램 카드뉴스 공통 에디토리얼 디자인 시스템.
@offet.magazine 레퍼런스의 절제된 매거진 타이포그래피·매트 텍스처·여백 비율을
config/brand.json 브랜드 설정에 맞게 구조화한다.

설계 원칙:
  1. 베이스라인 고정 렌더링: getbbox() 세로 크롭 대신 폰트 메트릭(ascent/descent)을
     유지해 따옴표·쉼표·괄호가 섞여도 줄 간격이 흔들리지 않게 한다.
  2. 설치된 검증 폰트 우선 + 시스템 폴백: ~/Library/Fonts/Pretendard(OFL)와
     macOS 기본 Avenir Next / Didot를 우선 사용하고, 미설치 환경에서는 AppleSDGothicNeo로
     안전하게 폴백해 자동화 크래시를 막는다.
  3. 결정적(deterministic) 질감: 매트 차콜 배경에 고정 시드 미세 노이즈를 얹어
     완전 검정(#000)의 단조로움을 없애되 재현성을 유지한다.
"""
from __future__ import annotations

from functools import lru_cache
import os
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).parent))
from brand_config import load_brand  # noqa: E402

_BRAND = load_brand()

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

PROJECT_FONTS = Path(__file__).resolve().parent.parent / "fonts"
USER_FONTS = Path.home() / "Library/Fonts"
WIN_FONTS = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
WIN_USER_FONTS = Path.home() / "AppData/Local/Microsoft/Windows/Fonts"
LINUX_FONTS = Path("/usr/share/fonts")
SYS_FONTS = Path("/System/Library/Fonts")
SUPP_FONTS = SYS_FONTS / "Supplemental"


def _pretendard(weight: str) -> list[tuple[Path, int]]:
    out: list[tuple[Path, int]] = []
    for base in (PROJECT_FONTS, WIN_USER_FONTS, WIN_FONTS, USER_FONTS, LINUX_FONTS):
        for ext in ("otf", "ttf"):
            out.append((base / f"Pretendard-{weight}.{ext}", 0))
    return out

# ── 컬러 토큰 (에디토리얼 모노크롬 + 브랜드 시그니처 포인트 컬러) ──
BG_OBSIDIAN = (14, 15, 19)          # #0E0F13 기본 캔버스
BG_CHARCOAL_TOP = (25, 28, 36)      # #191C24 상단 미세 리프트
SURFACE_CARD = (25, 28, 35, 232)    # 본문 포인트 카드 배경
SURFACE_CARD_BORDER = (255, 255, 255, 22)
DIVIDER_SUBTLE = (255, 255, 255, 26)

TEXT_WHITE = (255, 255, 255, 255)
TEXT_BODY = (238, 241, 246, 255)    # 순백보다 눈부심을 줄인 본문 오프화이트
TEXT_MUTED = (166, 173, 186, 255)
TEXT_FAINT = (118, 125, 138, 255)

_acc = tuple(_BRAND.get("accent_rgb", [108, 224, 232]))
_acc_b = tuple(_BRAND.get("accent_bright_rgb", [134, 234, 242]))
ACCENT_PRIMARY = (_acc[0], _acc[1], _acc[2], 255)
ACCENT_BRIGHT = (_acc_b[0], _acc_b[1], _acc_b[2], 255)
CTA_PEARL = (244, 246, 249, 255)          # 마지막 장 CTA 카드 밝은 펄 화이트
CTA_INK = (16, 18, 23, 255)               # CTA 카드 진한 잉크색

# ── 폰트 매핑 (역할별 경로 + Windows/macOS/Linux 폴백) ──
FONT_SPECS = {
    "ko_regular": _pretendard("Regular") + [(WIN_FONTS / "malgun.ttf", 0), (SYS_FONTS / "AppleSDGothicNeo.ttc", 0), (LINUX_FONTS / "opentype/noto/NotoSansCJK-Regular.ttc", 0), (LINUX_FONTS / "truetype/nanum/NanumGothic.ttf", 0)],
    "ko_medium": _pretendard("Medium") + [(WIN_FONTS / "malgun.ttf", 0), (SYS_FONTS / "AppleSDGothicNeo.ttc", 4)],
    "ko_semibold": _pretendard("SemiBold") + [(WIN_FONTS / "malgunbd.ttf", 0), (SYS_FONTS / "AppleSDGothicNeo.ttc", 5)],
    "ko_bold": _pretendard("Bold") + [(WIN_FONTS / "malgunbd.ttf", 0), (SYS_FONTS / "AppleSDGothicNeo.ttc", 6), (LINUX_FONTS / "opentype/noto/NotoSansCJK-Bold.ttc", 0), (LINUX_FONTS / "truetype/nanum/NanumGothicBold.ttf", 0)],
    "ko_extrabold": _pretendard("ExtraBold") + [(WIN_FONTS / "malgunbd.ttf", 0), (SYS_FONTS / "AppleSDGothicNeo.ttc", 7)],
    "ko_black": _pretendard("Black") + [(WIN_FONTS / "malgunbd.ttf", 0), (SYS_FONTS / "AppleSDGothicNeo.ttc", 8)],
    "en_regular": [(SYS_FONTS / "Avenir Next.ttc", 7), (WIN_FONTS / "segoeui.ttf", 0)] + _pretendard("Regular") + [(WIN_FONTS / "malgun.ttf", 0)],
    "en_medium": [(SYS_FONTS / "Avenir Next.ttc", 5), (WIN_FONTS / "seguisb.ttf", 0)] + _pretendard("Medium") + [(WIN_FONTS / "malgun.ttf", 0)],
    "en_demibold": [(SYS_FONTS / "Avenir Next.ttc", 2), (WIN_FONTS / "seguisb.ttf", 0)] + _pretendard("SemiBold") + [(WIN_FONTS / "malgunbd.ttf", 0)],
    "en_bold": [(SYS_FONTS / "Avenir Next.ttc", 0), (WIN_FONTS / "segoeuib.ttf", 0)] + _pretendard("Bold") + [(WIN_FONTS / "malgunbd.ttf", 0)],
    "serif_bold": [(SUPP_FONTS / "Didot.ttc", 2), (SUPP_FONTS / "Bodoni 72.ttc", 2), (SUPP_FONTS / "Georgia Bold.ttf", 0), (WIN_FONTS / "georgiab.ttf", 0), (LINUX_FONTS / "truetype/liberation/LiberationSerif-Bold.ttf", 0), (LINUX_FONTS / "truetype/dejavu/DejaVuSerif-Bold.ttf", 0)] + _pretendard("Black"),
    "serif_italic": [(SUPP_FONTS / "Didot.ttc", 1), (SUPP_FONTS / "Bodoni 72.ttc", 1), (SUPP_FONTS / "Georgia Bold Italic.ttf", 0), (WIN_FONTS / "georgiaz.ttf", 0), (LINUX_FONTS / "truetype/liberation/LiberationSerif-BoldItalic.ttf", 0), (LINUX_FONTS / "truetype/dejavu/DejaVuSerif-BoldItalic.ttf", 0)] + _pretendard("Bold"),
}


@lru_cache(maxsize=128)
def load_font(role: str, size: int) -> ImageFont.FreeTypeFont:
    """역할 키로 검증된 폰트를 로드한다. 설치 폰트가 없으면 macOS 시스템 폰트로 폴백한다."""
    size = max(8, int(round(size)))
    candidates = FONT_SPECS.get(role)
    if candidates is None:
        # 직접 파일명이 들어온 경우 (기존 compose.py 호환)
        candidates = [(USER_FONTS / role, 0), (SYS_FONTS / "AppleSDGothicNeo.ttc", 6)]
    for path, index in candidates:
        if path.exists():
            try:
                return ImageFont.truetype(str(path), size, index=index)
            except OSError:
                continue
    return ImageFont.load_default()


def measure_text(text: str, size: int, role: str = "ko_bold", tracking: float = -0.025) -> float:
    """자간(em 단위)을 반영한 정확한 가로 픽셀 폭을 계산한다."""
    if not text:
        return 0.0
    fnt = load_font(role, size)
    step_extra = size * tracking
    total = sum(fnt.getlength(ch) for ch in text)
    if len(text) > 1:
        total += step_extra * (len(text) - 1)
    return max(0.0, total)


def draw_tracked_text(
    draw: ImageDraw.ImageDraw,
    xy: tuple[float, float],
    text: str,
    size: int,
    fill: tuple[int, int, int, int],
    role: str = "ko_bold",
    tracking: float = -0.025,
) -> float:
    """베이스라인이 흔들리지 않게 글자 단위로 자간을 조절해 직접 그린다."""
    if not text:
        return 0.0
    fnt = load_font(role, size)
    x, y = float(xy[0]), float(xy[1])
    step_extra = size * tracking
    for i, ch in enumerate(text):
        draw.text((x, y), ch, font=fnt, fill=fill)
        x += fnt.getlength(ch) + (step_extra if i < len(text) - 1 else 0.0)
    return x - float(xy[0])


def text_metrics_height(size: int, role: str = "ko_bold") -> tuple[int, int, int]:
    """폰트의 (ascent, descent, line_box_height)를 반환한다."""
    fnt = load_font(role, size)
    ascent, descent = fnt.getmetrics()
    return ascent, descent, ascent + descent


def wrap_editorial_text(
    text: str,
    size: int,
    max_w: float,
    role: str = "ko_medium",
    tracking: float = -0.02,
) -> list[str]:
    """어절(공백) 단위로 자연스럽게 줄을 나누되, 단일 긴 어절은 글자 단위로 안전하게 분할한다."""
    words = text.split()
    if not words:
        return [""]
    lines: list[str] = []
    cur = ""
    for word in words:
        trial = f"{cur} {word}".strip()
        if not cur:
            if measure_text(word, size, role, tracking) <= max_w:
                cur = word
            else:
                # 공백 없는 아주 긴 단어가 프레임을 넘지 않도록 글자 단위 분할
                chunk = ""
                for ch in word:
                    if chunk and measure_text(chunk + ch, size, role, tracking) > max_w:
                        lines.append(chunk)
                        chunk = ch
                    else:
                        chunk += ch
                cur = chunk
        elif measure_text(trial, size, role, tracking) <= max_w:
            cur = trial
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


def make_editorial_canvas(w: int, h: int, seed: int = 2026) -> Image.Image:
    """@offet.magazine 매트 종이 질감에서 착안한 다크 차콜 에디토리얼 배경을 생성한다."""
    yy = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None]
    xx = np.linspace(0.0, 1.0, w, dtype=np.float32)[None, :]

    # 좌상단에 아주 은은한 스튜디오 라이트 리프트, 하단으로 갈수록 차분한 옵시디언
    radial = np.clip(1.0 - np.sqrt((xx - 0.18) ** 2 * 0.9 + (yy - 0.08) ** 2 * 1.15), 0.0, 1.0) ** 1.7
    base = np.zeros((h, w, 3), dtype=np.float32)
    for c in range(3):
        base[:, :, c] = BG_OBSIDIAN[c] + (BG_CHARCOAL_TOP[c] - BG_OBSIDIAN[c]) * (0.42 * (1.0 - yy) + 0.58 * radial)

    # 고정 시드 미세 모노크롬 그레인(±3.2 luma)으로 종이·필름 질감 부여
    rng = np.random.default_rng(seed)
    grain = rng.normal(0.0, 2.8, size=(h, w, 1)).astype(np.float32)
    rgb = np.clip(base + grain, 0, 255).astype(np.uint8)
    return Image.fromarray(rgb).convert("RGBA")


def make_cover_scrim(w: int, h: int, text_top_y: int) -> Image.Image:
    """상단 인물은 또렷하게 살리고, 하단 텍스트 구역만 벨벳처럼 깊게 잠그는 그라데이션 스크림."""
    yy = np.arange(h, dtype=np.float32)[:, None]
    # 텍스트 시작점보다 충분히 위에서부터 부드러운 S-커브로 어두워져 경계선이 티 나지 않게 한다
    start = max(h * 0.42, float(text_top_y) - 270.0)
    solid = min(h * 0.84, float(text_top_y) + 95.0)
    t = np.clip((yy - start) / max(1.0, solid - start), 0.0, 1.0)
    # smoothstep + 완만한 가속으로 자연스러운 암부 전환
    ease = (t * t * (3.0 - 2.0 * t)) ** 1.15
    alpha_v = ease * 246.0

    # 상단 모서리에도 아주 옅은 비네팅을 더해 인물 중심 집중도 상승
    xx = np.linspace(-1.0, 1.0, w, dtype=np.float32)[None, :]
    yn = np.linspace(-1.0, 1.0, h, dtype=np.float32)[:, None]
    edge = np.clip((xx ** 2 * 0.55 + np.clip(yn, -1.0, 0.0) ** 2 * 0.45) - 0.55, 0.0, 1.0)
    vig = edge * 52.0

    alpha = np.clip(np.maximum(alpha_v, vig), 0.0, 248.0).astype(np.uint8)
    rgba = np.zeros((h, w, 4), dtype=np.uint8)
    rgba[:, :, 0] = 8
    rgba[:, :, 1] = 9
    rgba[:, :, 2] = 12
    rgba[:, :, 3] = alpha
    return Image.fromarray(rgba)


def draw_alpha(canvas: Image.Image, draw_fn) -> None:
    """Pillow RGBA 직접 그리기의 알파 덮어쓰기 버그를 방지하기 위해 투명 레이어에 그린 뒤 alpha_composite한다."""
    overlay = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    draw_fn(ImageDraw.Draw(overlay))
    canvas.alpha_composite(overlay)


def draw_masthead_eyebrow(
    canvas: Image.Image,
    x: int,
    y: int,
    accent: tuple[int, int, int, int] = ACCENT_PRIMARY,
    brand_en: str = _BRAND["brand_name"].upper(),
    brand_ko: str = _BRAND["display_name"],
    size: int = 24,
) -> int:
    """@offet.magazine의 '| OFFet 오프엣' 감성을 이식한 얇은 수직 바 + 매거진 제호 아이브로우."""
    ko_size = int(round(size * 0.90))
    asc_en, _, _ = text_metrics_height(size, "en_demibold")
    asc_ko, _, _ = text_metrics_height(ko_size, "ko_medium")

    def _paint(draw: ImageDraw.ImageDraw) -> None:
        bar_h = int(round(size * 0.82))
        bar_w = 4
        # 영문 대문자 cap-height 영역에 수직 바를 광학적으로 정렬
        bar_y = y + max(2, int(round(asc_en - bar_h * 1.04)))
        draw.rounded_rectangle([x, bar_y, x + bar_w, bar_y + bar_h], radius=2, fill=accent)

        cx = x + bar_w + 14
        w_en = draw_tracked_text(
            draw,
            (cx, y),
            brand_en,
            size,
            fill=(255, 255, 255, 238),
            role="en_demibold",
            tracking=0.06,
        )
        if brand_ko:
            cx2 = cx + w_en + 14
            # 영문·한글 베이스라인 일치 보정
            y_ko = y + (asc_en - asc_ko) - 1
            draw_tracked_text(
                draw,
                (cx2, y_ko),
                brand_ko,
                ko_size,
                fill=(255, 255, 255, 165),
                role="ko_medium",
                tracking=-0.01,
            )

    draw_alpha(canvas, _paint)
    return int(size * 1.25)


def make_monogram_badge(diameter: int, bg: tuple[int, int, int, int], fg: tuple[int, int, int, int]) -> Image.Image:
    """config/brand.json 첫 글자가 정중앙에 배치된 원형 브랜드 배지."""
    # 2x 슈퍼샘플링으로 원형 경계를 매끄럽게 렌더링
    s = diameter * 2
    im = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.ellipse([0, 0, s - 1, s - 1], fill=bg)
    glyph = (_BRAND["brand_name"][:1] or "M").upper()
    fnt = load_font("serif_bold", int(s * 0.56))
    bbox = d.textbbox((0, 0), glyph, font=fnt)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    tx = (s - tw) / 2 - bbox[0]
    ty = (s - th) / 2 - bbox[1] - s * 0.02
    d.text((tx, ty), glyph, font=fnt, fill=fg)
    return im.resize((diameter, diameter), Image.LANCZOS)


def parse_inline_segments(text: str) -> list[tuple[str, bool]]:
    """'올해 [항공료만 1억] 반전 근황'에서 [강조] 구간을 분리해 (문자열, 강조여부) 목록을 반환한다."""
    import re
    parts = re.split(r"(\[[^\]]+\])", text)
    out: list[tuple[str, bool]] = []
    for p in parts:
        if not p:
            continue
        if p.startswith("[") and p.endswith("]") and len(p) > 2:
            out.append((p[1:-1], True))
        else:
            out.append((p, False))
    return out


def strip_inline_markup(text: str) -> str:
    """[강조] 대괄호를 제거한 순수 표시 문자열을 반환한다."""
    return "".join(seg for seg, _ in parse_inline_segments(text))


def draw_inline_highlighted_line(
    draw: ImageDraw.ImageDraw,
    xy: tuple[float, float],
    text: str,
    size: int,
    base_color: tuple[int, int, int, int],
    accent_color: tuple[int, int, int, int],
    role: str = "ko_bold",
    tracking: float = -0.032,
    underline_color: tuple[int, int, int, int] | None = None,
) -> float:
    """[키워드] 구간에 포인트 컬러 + 미세 하단 강조 바를 적용해 한 줄을 렌더링한다."""
    segments = parse_inline_segments(text)
    fnt = load_font(role, size)
    ascent, _, _ = text_metrics_height(size, role)
    step_extra = size * tracking
    x, y = float(xy[0]), float(xy[1])
    start_x = x

    for seg_idx, (seg, is_hi) in enumerate(segments):
        seg_start_x = x
        col = accent_color if is_hi else base_color
        for ch_idx, ch in enumerate(seg):
            draw.text((x, y), ch, font=fnt, fill=col)
            is_last_char = seg_idx == len(segments) - 1 and ch_idx == len(seg) - 1
            x += fnt.getlength(ch) + (0.0 if is_last_char else step_extra)
        if is_hi and underline_color is not None:
            seg_w = max(0.0, x - seg_start_x - (0.0 if seg_idx == len(segments) - 1 else step_extra))
            bar_y = y + ascent + max(8, int(size * 0.13))
            bar_h = max(4, int(size * 0.062))
            draw.rounded_rectangle(
                [seg_start_x, bar_y, seg_start_x + seg_w, bar_y + bar_h],
                radius=bar_h // 2,
                fill=underline_color,
            )

    return x - start_x


def make_circular_inset(photo_path: str | Path, diameter: int = 236, border: int = 7) -> Image.Image:
    """@offet.magazine 커버의 원형 인셋(PiP) 맥락 컷 — 흰 테두리 + 부드러운 그림자."""
    src = Image.open(photo_path).convert("RGB")
    side = min(src.width, src.height)
    left = (src.width - side) // 2
    top = int((src.height - side) * 0.25)
    cropped = src.crop((left, top, left + side, top + side))

    s = diameter * 2
    b = border * 2
    pad = 36
    canvas_s = s + pad * 2

    img_sq = cropped.resize((s - b * 2, s - b * 2), Image.LANCZOS).convert("RGBA")
    mask = Image.new("L", (s - b * 2, s - b * 2), 0)
    ImageDraw.Draw(mask).ellipse([0, 0, s - b * 2 - 1, s - b * 2 - 1], fill=255)

    out = Image.new("RGBA", (canvas_s, canvas_s), (0, 0, 0, 0))
    # 부드러운 그림자
    sh_mask = Image.new("L", (canvas_s, canvas_s), 0)
    ImageDraw.Draw(sh_mask).ellipse([pad, pad + 8, pad + s - 1, pad + s + 7], fill=135)
    sh = Image.new("RGBA", (canvas_s, canvas_s), (0, 0, 0, 255))
    sh.putalpha(sh_mask.filter(ImageFilter.GaussianBlur(18)))
    out.alpha_composite(sh)

    # 흰색 원형 테두리 + 사진 합성
    ring = Image.new("RGBA", (canvas_s, canvas_s), (0, 0, 0, 0))
    ImageDraw.Draw(ring).ellipse([pad, pad, pad + s - 1, pad + s - 1], fill=(255, 255, 255, 248))
    out.alpha_composite(ring)
    out.paste(img_sq, (pad + b, pad + b), mask)
    return out.resize((canvas_s // 2, canvas_s // 2), Image.LANCZOS)


def render_soft_shadow_layer(
    size_xy: tuple[int, int],
    draw_fn,
    blur_radius: float = 12.0,
    shadow_alpha: float = 0.32,
    offset_y: int = 4,
) -> Image.Image:
    """글자 외곽선 없이 가독성만 부드럽게 끌어올리는 소프트 섀도우 합성 레이어."""
    fg = Image.new("RGBA", size_xy, (0, 0, 0, 0))
    draw_fn(ImageDraw.Draw(fg))
    alpha = fg.getchannel("A").point(lambda v: int(v * shadow_alpha)).filter(ImageFilter.GaussianBlur(blur_radius))
    sh = Image.new("RGBA", size_xy, (0, 0, 0, 0))
    sh.putalpha(alpha)
    out = Image.new("RGBA", size_xy, (0, 0, 0, 0))
    out.alpha_composite(sh, (0, offset_y))
    out.alpha_composite(fg, (0, 0))
    return out


# ── 독립형 텍스트 렌더링 헬퍼 (외부 compose.py 의존 제거) ──
BOLD = "ko_bold"
HEAVY = "ko_black"


def text_line(text: str, size: int, role: str = HEAVY, squeeze: float = 0.94, tracking: float = -0.03) -> Image.Image:
    """한 줄 텍스트를 자간·장평(squeeze) 적용 RGBA 레이어로 렌더링한다."""
    fnt = load_font(role, size)
    width = max(1, int(sum(fnt.getlength(c) + size * tracking for c in text) + size))
    im = Image.new("RGBA", (width, max(1, int(size * 1.45))), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    x = size * 0.5
    for c in text:
        d.text((x, size * 0.12), c, font=fnt, fill=(255, 255, 255, 255))
        x += fnt.getlength(c) + size * tracking
    bbox = im.getbbox()
    if not bbox:
        return Image.new("RGBA", (1, 1), (0, 0, 0, 0))
    im = im.crop(bbox)
    if abs(squeeze - 1.0) > 1e-3:
        im = im.resize((max(1, int(im.width * squeeze)), im.height), Image.LANCZOS)
    return im
