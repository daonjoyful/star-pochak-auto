"""
매거진 Phase 2 에디토리얼 영상 클립 릴스 엔진 (9:16, 1080x1920, 30fps).
@offet.magazine 릴스 구조를 에디토리얼 매거진 브랜드 톤(card_style.py)으로 통합했다.

특징:
  1. 입력: 로컬 영상(--video) 또는 공개 URL(--url, yt-dlp <=1080p 안전 다운로드) + 구간 추출(--start, --duration).
  2. 자동 레이아웃 분기:
     - 세로 원본(비율 <= 0.75, 9:16 등): 풀스크린 채움 + 하단 58~75% 안전 영역 스크림 위 3줄 고CTA 헤드라인 고정 오버레이
       (인스타 하단 25% UI 및 우측 좋아요/댓글 버튼 열 회피).
     - 가로/정방/4:5 원본(비율 > 0.75, 16:9 등): 매트 다크 차콜 캔버스 중앙에 원본 비율 그대로 배치 +
       상단 안전 영역(y=155~490)에 제호·배지·3줄 고CTA 헤드라인 배치 + 하단 25% UI 여백 확보.
  3. 아웃트로 없음: 12~22초 클립이 매끄럽게 무한 루프되어 완시청률·리플레이 지표 최적화.
  4. 오디오 모드(--audio auto|original|bgm): 발언 클립은 원본 음성 loudnorm 정규화, 무음·비주얼 클립은 로열티 프리 BGM.
  5. 3지점 QC 시트 자동 생성(*_qc_sheet.jpg): 1초 / 50% / 끝-1초 프레임을 한 장에 모아 로고·자막 겹침 사전 검수.
  6. 출처 메타(--source-credit): 화면 워터마크 대신 <out>.meta.json에 기록해 캡션 정책에 따라 선택 활용.
  7. 안전 폴백 계약: 다운로드·프로브·인코딩 실패 시 명확한 종료코드(2/3/4)와 [FALLBACK_RECOMMENDED] 안내 출력.

Usage:
  python3 scripts/clip_reel.py \
      --video clip.mp4 --start 5 --duration 16 \
      --lines '"은퇴설? 생존 신고 왔어요"|올해 한국행 13번 에릭남…|쓴 [항공료만 1억] 반전 근황' \
      --tag "연예 근황" --audio auto --source-credit "MBC 라디오스타 공식 유튜브" \
      --out data/feed/<날짜>/n3_reel.mp4
"""
from __future__ import annotations

import argparse
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).parent))
from card_style import (  # noqa: E402
    ACCENT_BRIGHT,
    ACCENT_PRIMARY,
    TEXT_BODY,
    TEXT_FAINT,
    TEXT_MUTED,
    TEXT_WHITE,
    draw_alpha,
    draw_inline_highlighted_line,
    draw_masthead_eyebrow,
    draw_tracked_text,
    make_editorial_canvas,
    measure_text,
    render_soft_shadow_layer,
    strip_inline_markup,
    text_metrics_height,
)
from brand_config import find_bin as _cfg_find_bin, load_brand, validate_public_url  # noqa: E402
from news_card import TEMPLATES, _draw_cover_tag_pill, _fit_uniform_size  # noqa: E402

_B = load_brand()

ROOT = Path(__file__).resolve().parent.parent
W, H, FPS = 1080, 1920, 30
DEFAULT_BGM = ROOT / "assets/bgm/03_calm_night_jazz.mp3"

# 인스타 릴스 UI 안전 경계 (하단 25% 캡션/오디오 바, 우측 인터랙션 버튼 열)
REELS_TOP_SAFE = 152
REELS_BOTTOM_SAFE = 1440  # H * 0.75
REELS_RIGHT_BTN_SAFE = 136  # 우측 버튼 열 회피 여백

# 2026-12-13 A안(초안전형) 저작권 고위험 소스 하드 차단 규칙:
# JTBC 〈아는 형님〉 본방송 클립 Meta Rights Manager 즉시 차단 사건 재발 방지.
# 모든 TV 방송사·음원사 MV·OTT·스포츠 중계권자 소스를 다운로드/인코딩 전에 코드 레벨에서 차단하고
# 정지 카드뉴스·정지 카드 릴스(news_reel.py)로 안전 폴백시킨다.
COPYRIGHT_BLOCK_RULES: tuple[tuple[str, str], ...] = (
    (
        "국내외 TV 방송사/종편/보도채널",
        r"(?:\bjtbc\b|knowingbros|아는\s*형님|최강야구|냉장고를\s*부탁해|이혼숙려캠프|뭉쳐야\s*찬다|"
        r"\bmbc\b|mbcentertainment|mbcnews|엠뚜루마뚜루|나\s*혼자\s*산다|전지적\s*참견\s*시점|라디오스타|놀면\s*뭐하니|"
        r"\bsbs\b|sbs\s*catch|런닝맨|미운\s*우리\s*새끼|동상이몽|골\s*때리는\s*그녀들|그것이\s*알고\s*싶다|"
        r"\bkbs\b|편스토랑|1박\s*2일|슈퍼맨이\s*돌아왔다|불후의\s*명곡|살림남|"
        r"\btvn\b|cj\s*enm|cjenm|\bmnet\b|\bocn\b|유\s*퀴즈|유퀴즈|놀라운\s*토요일|지구오락실|환승연애|"
        r"채널\s*a|channel\s*a|channela|tv\s*조선|tv조선|tvchosun|\bmbn\b|\bena\b|\bebs\b|\bytn\b|연합뉴스\s*tv|연합뉴스|yonhapnews|뉴시스|newsis|뉴스1|news1|"
        r"신랑수업|나는\s*솔로|나는솔로|미스트롯|미스터트롯|현역가왕|"
        r"\b\d{6}\s*방송|방송사\s*공식|선공개\s*영상|\[선공개\]|본방송)",
    ),
    (
        "저작권 고위험 인물/IP",
        r"(?:지드래곤|g-?dragon|\bgd\b|권지용)",
    ),
    (
        "음원사/기획사 공식 MV",
        r"(?:\bhybe\b|smtown|jyp\s*entertainment|jypentertainment|yg\s*entertainment|ygentertainment|"
        r"1thek|stone\s*music|starship\s*tv|bighit|pledis|\bador\b|\bvevo\b|genie\s*music|"
        r"official\s*m/?v|\bm/v\b|\bmv\b|뮤직비디오|music\s*video|performance\s*video)",
    ),
    (
        "OTT 오리지널 플랫폼",
        r"(?:netflix|넷플릭스|disney\s*\+|disney\s*plus|디즈니\s*\+|디즈니\s*플러스|"
        r"coupang\s*play|쿠팡\s*플레이|\btving\b|티빙|\bwavve\b|웨이브|\bwatcha\b|왓챠|"
        r"apple\s*tv|prime\s*video|\bhbo\b|paramount\s*\+)",
    ),
    (
        "스포츠 중계권자/리그 공식",
        r"(?:spotv|스포티비|\bkbo\b|\bkbl\b|kleague|k리그|\bfifa\b|\buefa\b|\bnba\b|\bmlb\b|\bnfl\b|\bufc\b|"
        r"premier\s*league|champions\s*league|sbs\s*sports|kbs\s*n\s*sports|mbc\s*sports)",
    ),
)


def check_copyright_risk(
    *,
    source_credit: str = "",
    uploader: str = "",
    channel: str = "",
    title: str = "",
    url: str = "",
    video_name: str = "",
) -> tuple[str, str] | None:
    """방송사·음원사 MV·OTT·스포츠 중계 소스를 탐지해 (카테고리, 매칭토큰)을 반환한다.

    의도: 헤드라인(--lines)은 개인 유튜브 발언 인용일 수 있어 제외하고,
    실제 영상 소유자를 가리키는 업로더·채널·원본 제목·출처·파일명만 엄격 검사한다.
    """
    haystack = " | ".join(
        str(v).strip() for v in (source_credit, uploader, channel, title, url, video_name) if v
    )
    if not haystack:
        return None
    for category, pattern in COPYRIGHT_BLOCK_RULES:
        m = re.search(pattern, haystack, flags=re.IGNORECASE)
        if m:
            return category, m.group(0)
    return None


def probe_url_metadata(url: str, ytdlp_bin: str | None, timeout_sec: int = 30) -> dict:
    """다운로드 전 yt-dlp 메타만 가볍게 조회해 저작권 고위험 채널을 사전에 걸러낸다."""
    if not ytdlp_bin:
        fail_for_fallback(2, "yt-dlp 미설치 — URL 메타 조회 불가")
    cmd = [
        ytdlp_bin,
        "--no-playlist",
        "--no-warnings",
        "--skip-download",
        "--dump-single-json",
        url,
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_sec)
    except subprocess.TimeoutExpired:
        fail_for_fallback(2, f"yt-dlp 메타 조회 시간 초과 ({timeout_sec}s)")
    if res.returncode != 0:
        err_tail = (res.stderr or res.stdout or "").strip().splitlines()[-1:] or ["원인 불명"]
        fail_for_fallback(2, f"yt-dlp 메타 조회 실패: {err_tail[0]}")
    try:
        raw = json.loads(res.stdout)
        return {
            "title": raw.get("title", ""),
            "uploader": raw.get("uploader", "") or raw.get("channel", ""),
            "channel": raw.get("channel", ""),
            "webpage_url": raw.get("webpage_url", url),
            "extractor": raw.get("extractor_key", ""),
        }
    except Exception:
        return {"webpage_url": url}


def find_bin(name: str, extra_paths: tuple[str, ...]) -> str:
    """크론/자동화 환경의 좁은 PATH에서도 실행 파일을 안정적으로 찾는다."""
    for p in extra_paths:
        if Path(p).is_file():
            return p
    found = shutil.which(name)
    if found:
        return found
    raise FileNotFoundError(f"필수 도구 '{name}'을 찾을 수 없습니다.")


def resolve_tools() -> tuple[str, str, str | None]:
    ffmpeg = _cfg_find_bin("ffmpeg", "FFMPEG_BIN")
    ffprobe = _cfg_find_bin("ffprobe", "FFPROBE_BIN")
    ytdlp = None
    try:
        ytdlp = _cfg_find_bin("yt-dlp", "YTDLP_BIN")
    except RuntimeError:
        py_scripts = Path(sys.executable).parent / "Scripts" / ("yt-dlp.exe" if sys.platform == "win32" else "yt-dlp")
        if py_scripts.is_file():
            ytdlp = str(py_scripts)
    return ffmpeg, ffprobe, ytdlp


def fail_for_fallback(code: int, reason: str) -> None:
    """자동화가 정지 카드 기반 news_reel.py + cover_url로 안전 폴백할 수 있도록 명확히 종료한다."""
    print(f"[FALLBACK_RECOMMENDED] clip_reel 실패 (code={code}): {reason}", file=sys.stderr)
    sys.exit(code)


def download_clip(url: str, tmp_dir: Path, ytdlp_bin: str | None, timeout_sec: int = 90) -> tuple[Path, dict]:
    """yt-dlp로 1080p 이하 공개 MP4 클립을 안전하게 내려받는다(로그인/쿠키 우회 금지)."""
    if not ytdlp_bin:
        fail_for_fallback(2, "yt-dlp 미설치 — URL 다운로드 불가")
    out_tpl = str(tmp_dir / "source.%(ext)s")
    cmd = [
        ytdlp_bin,
        "--no-playlist",
        "--no-warnings",
        "--write-info-json",
        "--max-filesize", "120M",
        "-f", "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/b[height<=1080][ext=mp4]/bv*[height<=1080]+ba/b[height<=1080]",
        "--merge-output-format", "mp4",
        "-o", out_tpl,
        url,
    ]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_sec)
    except subprocess.TimeoutExpired:
        fail_for_fallback(2, f"yt-dlp 다운로드 시간 초과 ({timeout_sec}s)")
    if res.returncode != 0:
        err_tail = (res.stderr or res.stdout or "").strip().splitlines()[-1:] or ["원인 불명"]
        fail_for_fallback(2, f"yt-dlp 실패: {err_tail[0]}")

    mp4s = sorted(tmp_dir.glob("source*.mp4"))
    if not mp4s:
        # 확장자가 mkv/webm 등으로 병합된 경우 대비
        cands = [p for p in tmp_dir.glob("source.*") if p.suffix.lower() in (".mp4", ".mov", ".mkv", ".webm")]
        if not cands:
            fail_for_fallback(2, "다운로드된 영상 파일을 찾을 수 없음")
        video_path = cands[0]
    else:
        video_path = mp4s[0]

    info = {}
    info_jsons = sorted(tmp_dir.glob("source*.info.json"))
    if info_jsons:
        try:
            raw = json.loads(info_jsons[0].read_text())
            info = {
                "title": raw.get("title", ""),
                "uploader": raw.get("uploader", "") or raw.get("channel", ""),
                "webpage_url": raw.get("webpage_url", url),
                "extractor": raw.get("extractor_key", ""),
            }
        except Exception:
            info = {"webpage_url": url}
    return video_path, info


def probe_media(video_path: Path, ffprobe_bin: str) -> dict:
    """영상 해상도(회전 메타 반영), 길이, 오디오 스트림 존재 여부를 정밀 분석한다."""
    cmd = [
        ffprobe_bin,
        "-v", "error",
        "-print_format", "json",
        "-show_format",
        "-show_streams",
        str(video_path),
    ]
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, check=True).stdout
        data = json.loads(out)
    except Exception as exc:
        fail_for_fallback(3, f"ffprobe 분석 실패: {exc}")

    v_stream = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in data.get("streams", []) if s.get("codec_type") == "audio"), None)
    if not v_stream:
        fail_for_fallback(3, "비디오 스트림이 없는 파일")

    vw, vh = int(v_stream["width"]), int(v_stream["height"])
    # 스마트폰 세로 영상의 rotation 메타데이터 보정
    rot = 0
    for sd in v_stream.get("side_data_list", []):
        if "rotation" in sd:
            rot = int(abs(float(sd["rotation"])))
            break
    if rot == 0 and "tags" in v_stream and "rotate" in v_stream["tags"]:
        rot = int(abs(float(v_stream["tags"]["rotate"])))
    if rot in (90, 270):
        vw, vh = vh, vw

    dur = float(v_stream.get("duration") or data.get("format", {}).get("duration") or 0.0)
    if dur < 1.0:
        fail_for_fallback(3, f"영상 길이가 너무 짧음 ({dur:.2f}s)")

    return {
        "width": vw,
        "height": vh,
        "aspect": vw / max(1, vh),
        "duration": dur,
        "has_audio": a_stream is not None,
        "vcodec": v_stream.get("codec_name", ""),
        "acodec": a_stream.get("codec_name", "") if a_stream else None,
    }


def detect_audio_mean_db(video_path: Path, start: float, duration: float, ffmpeg_bin: str) -> float | None:
    """auto 오디오 모드 판정을 위해 추출 구간의 평균 음량(dB)을 측정한다."""
    cmd = [
        ffmpeg_bin,
        "-hide_banner",
        "-ss", f"{start:.2f}",
        "-t", f"{min(duration, 8.0):.2f}",
        "-i", str(video_path),
        "-vn",
        "-af", "volumedetect",
        "-f", "null",
        "-",
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    m = re.search(r"mean_volume:\s*([-+]?\d+(?:\.\d+)?)\s*dB", res.stderr or "")
    return float(m.group(1)) if m else None


def parse_headline_lines(a: argparse.Namespace) -> list[str]:
    """--lines '줄1|줄2|줄3' 또는 --title/--sub/--line3 양쪽 입력을 통합 파싱한다."""
    if a.lines:
        return [x.strip() for x in a.lines.split("|") if x.strip()][:3]
    return [x.strip() for x in (a.title, a.sub, a.line3) if x and x.strip()][:3]


def make_vertical_scrim(w: int, h: int, band_top: int, band_bottom: int) -> Image.Image:
    """세로 9:16 릴스용 스크림: 상단 얼굴/행동은 살리고 헤드라인 구역과 하단 UI만 부드럽게 잠근다."""
    yy = np.arange(h, dtype=np.float32)[:, None]
    fade_start = max(h * 0.44, float(band_top) - 210.0)
    peak_y = float(band_top) + 40.0
    t = np.clip((yy - fade_start) / max(1.0, peak_y - fade_start), 0.0, 1.0)
    ease = (t * t * (3.0 - 2.0 * t)) ** 1.1
    # 헤드라인 뒤는 78% 암부로 또렷한 가독성 확보, 최하단 UI 영역은 88%까지 자연스럽게 이어짐
    tail_t = np.clip((yy - float(band_bottom)) / max(1.0, float(h - band_bottom)), 0.0, 1.0)
    alpha_v = ease * 204.0 + tail_t * 28.0

    # 상단 상태바 쪽 미세 암부
    top_t = np.clip(1.0 - yy / 220.0, 0.0, 1.0) ** 1.8
    top_v = top_t * 68.0

    alpha = np.clip(np.maximum(alpha_v, top_v), 0.0, 236.0).astype(np.uint8)
    rgba = np.zeros((h, w, 4), dtype=np.uint8)
    rgba[:, :, 0] = 8
    rgba[:, :, 1] = 9
    rgba[:, :, 2] = 12
    rgba[:, :, 3] = alpha
    return Image.fromarray(rgba)


def build_vertical_overlay(tpl: dict, lines: list[str], a: argparse.Namespace) -> Image.Image:
    """세로 원본(9:16 풀스크린) 위에 합성할 투명 RGBA 오버레이(하단 58~75% 안전 영역)."""
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    if not lines:
        return im

    left = 68
    right_edge = W - REELS_RIGHT_BTN_SAFE
    maxw = right_edge - left
    role = "ko_bold"
    tracking = -0.032

    plain_lines = [strip_inline_markup(x) for x in lines]
    base_size = 70 if len(lines) <= 2 else 64
    size = _fit_uniform_size(plain_lines, base_size, 42, maxw, role=role, tracking=tracking)
    _, _, box_h = text_metrics_height(size, role)
    line_step = int(round(size * 1.28))
    block_h = line_step * (len(lines) - 1) + box_h

    eyebrow_size = 22
    eyebrow_gap = 22
    eyebrow_h = int(eyebrow_size * 1.25)

    # 하단 25% 인스타 UI(y=1440) 위로 36px 여유를 두고 고정 → 58~73% 구간에 정확히 안착
    text_bottom_y = REELS_BOTTOM_SAFE - 36
    text_top_y = text_bottom_y - block_h
    eyebrow_y = text_top_y - eyebrow_gap - eyebrow_h

    im.alpha_composite(make_vertical_scrim(W, H, eyebrow_y, text_bottom_y))

    accent_col = tpl.get("accent_text", tpl["accent"])
    underline_col = (tpl["accent"][0], tpl["accent"][1], tpl["accent"][2], 205)

    def _draw_headline(d: ImageDraw.ImageDraw) -> None:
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

    im.alpha_composite(render_soft_shadow_layer((W, H), _draw_headline, blur_radius=12.0, shadow_alpha=0.45, offset_y=4))
    draw_masthead_eyebrow(
        im,
        left,
        eyebrow_y,
        accent=tpl["accent"],
        brand_en=tpl.get("brand_en", _B["brand_name"].upper()),
        brand_ko=tpl.get("brand_ko", "매거진"),
        size=eyebrow_size,
    )
    if a.tag:
        _draw_cover_tag_pill(im, right_edge, eyebrow_y + eyebrow_h / 2 - 1, a.tag, tpl["accent"])

    return im


def build_letterbox_canvas(
    tpl: dict,
    lines: list[str],
    a: argparse.Namespace,
    src_aspect: float,
) -> tuple[Image.Image, dict]:
    """가로/정방/4:5 원본용 9:16 매트 차콜 에디토리얼 프레임과 영상 배치 좌표(x, y, w, h)를 계산한다."""
    im = make_editorial_canvas(W, H, seed=2026)

    left = 68
    right_edge = W - left
    maxw = right_edge - left
    role = "ko_bold"
    tracking = -0.032

    # 1) 상단 에디토리얼 헤드라인 영역 (y = 166 ~ 최대 520)
    eyebrow_size = 23
    eyebrow_h = int(eyebrow_size * 1.25)
    eyebrow_y = REELS_TOP_SAFE + 16

    draw_masthead_eyebrow(
        im,
        left,
        eyebrow_y,
        accent=tpl["accent"],
        brand_en=tpl.get("brand_en", _B["brand_name"].upper()),
        brand_ko=tpl.get("brand_ko", "매거진"),
        size=eyebrow_size,
    )
    if a.tag:
        _draw_cover_tag_pill(im, right_edge, eyebrow_y + eyebrow_h / 2 - 1, a.tag, tpl["accent"])

    accent_col = tpl.get("accent_text", tpl["accent"])
    underline_col = (tpl["accent"][0], tpl["accent"][1], tpl["accent"][2], 205)

    text_top_y = eyebrow_y + eyebrow_h + 26
    header_bottom_y = text_top_y
    if lines:
        plain_lines = [strip_inline_markup(x) for x in lines]
        base_size = 76 if len(lines) <= 2 else 68
        size = _fit_uniform_size(plain_lines, base_size, 46, maxw, role=role, tracking=tracking)
        _, _, box_h = text_metrics_height(size, role)
        line_step = int(round(size * 1.28))

        def _draw_headline(d: ImageDraw.ImageDraw) -> None:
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

        im.alpha_composite(render_soft_shadow_layer((W, H), _draw_headline, blur_radius=8.0, shadow_alpha=0.22, offset_y=3))
        header_bottom_y = text_top_y + line_step * (len(lines) - 1) + box_h

    # 섹션 포인트 바 + 헤어라인
    div_y = header_bottom_y + 28
    draw_alpha(im, lambda d: (
        d.rectangle([left, div_y + 1, right_edge, div_y + 2], fill=(255, 255, 255, 28)),
        d.rounded_rectangle([left, div_y, left + 56, div_y + 3], radius=2, fill=tpl["accent"]),
    ))

    # 2) 영상 배치 좌표 계산 (상단 헤더 아래 ~ 하단 25% UI 안전 영역 위)
    zone_top = div_y + 30
    sub_reserve = 86 if a.subtitle else 44
    zone_bottom = REELS_BOTTOM_SAFE - sub_reserve
    avail_h = max(360, zone_bottom - zone_top)

    vid_w = W
    vid_h = int(round(vid_w / src_aspect))
    if vid_h > avail_h:
        vid_h = avail_h
        vid_w = int(round(vid_h * src_aspect))
    # H.264 yuv420p 짝수 픽셀 보장
    vid_w = max(2, (vid_w // 2) * 2)
    vid_h = max(2, (vid_h // 2) * 2)
    vid_x = ((W - vid_w) // 2 // 2) * 2
    vid_y = zone_top + max(0, (avail_h - vid_h) // 2)

    # 영상 위아래 1px 에디토리얼 프레임 보더
    draw_alpha(im, lambda d: (
        d.rectangle([vid_x, vid_y - 1, vid_x + vid_w, vid_y], fill=(255, 255, 255, 36)),
        d.rectangle([vid_x, vid_y + vid_h, vid_x + vid_w, vid_y + vid_h + 1], fill=(255, 255, 255, 36)),
    ))

    # 3) 영상 하단 보조 노트(선택) — 인스타 우측 버튼 열·하단 25% 회피
    if a.subtitle:
        sub_y = vid_y + vid_h + 28
        sub_maxw = W - left - REELS_RIGHT_BTN_SAFE
        sub_size = _fit_uniform_size([a.subtitle], 28, 20, sub_maxw, role="ko_medium", tracking=-0.015)
        draw_alpha(im, lambda d: draw_tracked_text(d, (left, sub_y), a.subtitle, sub_size, TEXT_BODY, role="ko_medium", tracking=-0.015))
    else:
        meta_y = vid_y + vid_h + 22
        draw_alpha(im, lambda d: draw_tracked_text(d, (left, meta_y), f"{_B['handle']}  ·  {_B['tagline']}", 21, TEXT_FAINT, role="en_regular", tracking=0.02))

    return im, {"x": vid_x, "y": vid_y, "w": vid_w, "h": vid_h}


def build_qc_sheet(
    out_mp4: Path,
    qc_out: Path,
    ffmpeg_bin: str,
    meta: dict,
) -> Path:
    """생성된 릴스의 1초 / 50% / 끝-1초 3지점 프레임을 추출해 QC 검수 시트를 생성한다."""
    dur = float(meta["duration"])
    stamps = [
        ("1초 (초반 훅)", min(1.0, max(0.0, dur * 0.12))),
        ("50% (중간 전개)", dur * 0.50),
        ("끝-1초 (루프 직전)", max(0.0, dur - 1.0)),
    ]
    tw, th = 360, 640
    pad, gap, head_h, lbl_h = 36, 20, 108, 36
    sheet_w = pad * 2 + tw * 3 + gap * 2
    sheet_h = pad + head_h + lbl_h + th + pad

    sheet = Image.new("RGB", (sheet_w, sheet_h), (13, 15, 20))
    d = ImageDraw.Draw(sheet)

    mode_label = "9:16 FULLSCREEN" if meta["layout_mode"] == "vertical_full" else "16:9 / LETTERBOX"
    draw_tracked_text(
        d,
        (pad, pad),
        f"{_B['brand_name'].upper()} REEL QC SHEET — {mode_label}",
        26,
        TEXT_WHITE,
        role="en_demibold",
        tracking=0.03,
    )
    sub_info = (
        f"{meta['width']}x{meta['height']} · {meta['fps']}fps · {dur:.1f}s · "
        f"audio={meta['audio_mode']} · size={meta['size_mb']:.2f}MB"
    )
    draw_tracked_text(d, (pad, pad + 38), sub_info, 18, ACCENT_PRIMARY, role="en_medium", tracking=0.01)
    credit_line = f"출처 메타(화면 미표기): {meta.get('source_credit') or '미지정'}   |   붉은 점선 = 인스타 하단 25% UI 경계"
    draw_tracked_text(d, (pad, pad + 68), credit_line, 17, TEXT_MUTED, role="ko_regular", tracking=-0.01)

    y_lbl = pad + head_h
    y_img = y_lbl + lbl_h
    safe_line_y = y_img + int(th * 0.75)

    for idx, (label, ts) in enumerate(stamps):
        x = pad + idx * (tw + gap)
        draw_tracked_text(d, (x, y_lbl + 4), f"{label} ({ts:.1f}s)", 19, TEXT_WHITE, role="ko_semibold", tracking=-0.01)
        png_bytes = subprocess.run(
            [
                ffmpeg_bin,
                "-v", "error",
                "-ss", f"{ts:.2f}",
                "-i", str(out_mp4),
                "-frames:v", "1",
                "-vf", f"scale={tw}:{th}",
                "-f", "image2pipe",
                "-vcodec", "png",
                "-",
            ],
            capture_output=True,
            check=True,
        ).stdout
        frame_im = Image.open(io.BytesIO(png_bytes)).convert("RGB")
        sheet.paste(frame_im, (x, y_img))
        d.rectangle([x, y_img, x + tw - 1, y_img + th - 1], outline=(56, 62, 74), width=1)
        # 인스타 하단 25% UI 안전 경계 점선 표시 (로고·텍스트 겹침 즉시 확인)
        for dx in range(x, x + tw, 14):
            d.line([(dx, safe_line_y), (min(x + tw - 1, dx + 7), safe_line_y)], fill=(235, 92, 92), width=2)

    qc_out.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(qc_out, quality=93)
    return qc_out


def main() -> None:
    ap = argparse.ArgumentParser(description="매거진 Phase 2 영상 클립 기반 에디토리얼 릴스 생성기")
    src_group = ap.add_mutually_exclusive_group(required=True)
    src_group.add_argument("--video", help="로컬 원본 영상 경로")
    src_group.add_argument("--url", help="공개 영상 URL (yt-dlp로 <=1080p 안전 다운로드)")

    ap.add_argument("--start", type=float, default=0.0, help="클립 시작 시각(초)")
    ap.add_argument("--duration", type=float, default=16.0, help="추출 길이(초, 권장 12~22초)")
    ap.add_argument("--crop-top", type=int, default=0, help="상단 사전 크롭 픽셀(로고/여백 제거)")
    ap.add_argument("--crop-bottom", type=int, default=0, help="하단 사전 크롭 픽셀(자막/티커 제거)")
    ap.add_argument("--crop-left", type=int, default=0, help="좌측 사전 크롭 픽셀")
    ap.add_argument("--crop-right", type=int, default=0, help="우측 사전 크롭 픽셀")

    ap.add_argument("--lines", default="", help='파이프 구분 2~3줄 헤드라인 (예: "줄1|줄2|[강조] 줄3")')
    ap.add_argument("--title", default="", help="1번째 줄 (--lines 미사용 시)")
    ap.add_argument("--sub", default="", help="2번째 줄 (--lines 미사용 시)")
    ap.add_argument("--line3", default="", help="3번째 줄 (--lines 미사용 시)")
    ap.add_argument("--accent-line", type=int, default=0, help="강조색을 입힐 줄 번호(1~3), [강조] 미사용 시")
    ap.add_argument("--tag", default="", help="아이브로우 우측 카테고리 배지 (예: 연예 근황, 화제 발언)")
    ap.add_argument("--subtitle", default="", help="가로 레터박스 모드 영상 하단 1줄 보조 설명")

    ap.add_argument("--audio", choices=("auto", "original", "bgm"), default="auto", help="오디오 처리 방식")
    ap.add_argument("--bgm", default=str(DEFAULT_BGM), help="BGM MP3 경로 (--audio bgm 또는 무음 폴백 시)")
    ap.add_argument("--bgm-start", type=float, default=8.0, help="BGM 시작 위치(초)")
    ap.add_argument("--bgm-volume", type=float, default=0.55, help="BGM 볼륨 (0.0~1.0)")

    ap.add_argument("--source-credit", default="", help="원본 출처 메타 (화면 미표기, meta.json에 기록)")
    ap.add_argument("--template", choices=TEMPLATES, default="default")
    ap.add_argument("--out", required=True, help="출력 MP4 경로")
    ap.add_argument("--qc-out", default="", help="3지점 QC 시트 출력 JPG 경로 (기본: <out>_qc_sheet.jpg)")
    ap.add_argument("--no-qc", action="store_true", help="QC 시트 생성 생략")
    a = ap.parse_args()

    try:
        ffmpeg_bin, ffprobe_bin, ytdlp_bin = resolve_tools()
    except (FileNotFoundError, RuntimeError) as exc:
        fail_for_fallback(2, str(exc))

    tpl = TEMPLATES[a.template]
    lines = parse_headline_lines(a)
    out_path = Path(a.out).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    qc_path = Path(a.qc_out).resolve() if a.qc_out else out_path.with_name(f"{out_path.stem}_qc_sheet.jpg")

    with tempfile.TemporaryDirectory(prefix="clip_reel_") as td:
        tmp_dir = Path(td)
        url_info: dict = {}
        if a.url:
            # 다운로드 전 메타데이터 선조회 + 저작권 고위험 소스(TV 방송사·음원사 MV·OTT·스포츠) 즉시 차단
            pre_info = probe_url_metadata(a.url, ytdlp_bin)
            hit = check_copyright_risk(
                source_credit=a.source_credit,
                uploader=pre_info.get("uploader", ""),
                channel=pre_info.get("channel", ""),
                title=pre_info.get("title", ""),
                url=pre_info.get("webpage_url", a.url),
            )
            if hit:
                fail_for_fallback(
                    2,
                    f"저작권 고위험 소스 차단 [{hit[0]}: '{hit[1]}'] — 방송사·음원사 MV·OTT·스포츠 클립은 사용 금지(정지 카드뉴스/news_reel.py로 폴백)",
                )
            src_video, url_info = download_clip(a.url, tmp_dir, ytdlp_bin)
            # 다운로드 완료 후 실제 info.json 기준으로 2차 검증
            hit2 = check_copyright_risk(
                source_credit=a.source_credit,
                uploader=url_info.get("uploader", ""),
                title=url_info.get("title", ""),
                url=url_info.get("webpage_url", a.url),
            )
            if hit2:
                fail_for_fallback(
                    2,
                    f"저작권 고위험 소스 차단 [{hit2[0]}: '{hit2[1]}'] — 정지 카드뉴스/news_reel.py로 폴백",
                )
        else:
            # 로컬 파일 우회 방지: --video 사용 시 출처(--source-credit) 기재 및 저작권 검증 필수
            if not a.source_credit.strip():
                fail_for_fallback(
                    2,
                    "로컬 영상(--video)은 저작권 검증을 위해 --source-credit(실제 채널·출처명) 기재가 필수입니다",
                )
            src_video = Path(a.video).resolve()
            hit = check_copyright_risk(
                source_credit=a.source_credit,
                video_name=src_video.name,
            )
            if hit:
                fail_for_fallback(
                    2,
                    f"저작권 고위험 소스 차단 [{hit[0]}: '{hit[1]}'] — 방송사·음원사 MV·OTT·스포츠 클립은 사용 금지(정지 카드뉴스/news_reel.py로 폴백)",
                )
            if not src_video.is_file():
                fail_for_fallback(3, f"로컬 영상 파일 없음: {src_video}")

        info = probe_media(src_video, ffprobe_bin)

        # 사전 크롭 보정
        eff_w = info["width"] - a.crop_left - a.crop_right
        eff_h = info["height"] - a.crop_top - a.crop_bottom
        if eff_w < 120 or eff_h < 120:
            fail_for_fallback(3, f"사전 크롭 후 유효 해상도가 너무 작음 ({eff_w}x{eff_h})")
        eff_aspect = eff_w / eff_h

        # 추출 구간 안전 클램핑 (최소 3초, 최대 원본 잔여 길이 및 59초)
        start = max(0.0, min(a.start, max(0.0, info["duration"] - 3.0)))
        avail_dur = max(0.0, info["duration"] - start)
        duration = min(max(3.0, a.duration), avail_dur, 59.0)
        if duration < 3.0:
            fail_for_fallback(3, f"인스타 릴스 최소 길이(3초) 미만: {duration:.2f}s")

        # 오디오 모드 결정 (auto: 원본 오디오가 유의미한 음량이면 original, 아니면 bgm)
        audio_mode = a.audio
        mean_db = None
        if audio_mode == "auto":
            if info["has_audio"]:
                mean_db = detect_audio_mean_db(src_video, start, duration, ffmpeg_bin)
                audio_mode = "original" if (mean_db is not None and mean_db > -55.0) else "bgm"
            else:
                audio_mode = "bgm"
        elif audio_mode == "original" and not info["has_audio"]:
            print("⚠️ 원본에 오디오 스트림이 없어 로열티 프리 BGM으로 전환합니다.", file=sys.stderr)
            audio_mode = "bgm"

        bgm_path = Path(a.bgm)
        if audio_mode == "bgm" and not bgm_path.is_file():
            fail_for_fallback(4, f"BGM 파일 없음: {bgm_path}")

        # 사전 크롭 필터 조각
        pre_crop = ""
        if any((a.crop_top, a.crop_bottom, a.crop_left, a.crop_right)):
            pre_crop = f"crop={eff_w}:{eff_h}:{a.crop_left}:{a.crop_top},"

        # 레이아웃 모드 결정 (세로 <= 0.75 vs 가로/정방/4:5 > 0.75)
        is_vertical = eff_aspect <= 0.75
        layout_mode = "vertical_full" if is_vertical else "letterbox_editorial"

        if is_vertical:
            ov_png = tmp_dir / "overlay.png"
            build_vertical_overlay(tpl, lines, a).save(ov_png)
            inputs = [
                "-ss", f"{start:.2f}",
                "-t", f"{duration:.2f}",
                "-i", str(src_video),
                "-loop", "1",
                "-t", f"{duration:.2f}",
                "-i", str(ov_png),
            ]
            v_filter = (
                f"[0:v]{pre_crop}scale={W}:{H}:force_original_aspect_ratio=increase:flags=lanczos,"
                f"crop={W}:{H},fps={FPS},setsar=1[vbase];"
                f"[vbase][1:v]overlay=0:0:shortest=1,scale=out_color_matrix=bt709:out_range=tv,format=yuv420p[vout]"
            )
            box = {"x": 0, "y": 0, "w": W, "h": H}
        else:
            bg_png = tmp_dir / "canvas.png"
            bg_im, box = build_letterbox_canvas(tpl, lines, a, eff_aspect)
            bg_im.save(bg_png)
            inputs = [
                "-ss", f"{start:.2f}",
                "-t", f"{duration:.2f}",
                "-i", str(src_video),
                "-loop", "1",
                "-t", f"{duration:.2f}",
                "-i", str(bg_png),
            ]
            v_filter = (
                f"[0:v]{pre_crop}scale={box['w']}:{box['h']}:flags=lanczos,fps={FPS},setsar=1[vclip];"
                f"[1:v]fps={FPS},setsar=1[bg];"
                f"[bg][vclip]overlay={box['x']}:{box['y']}:shortest=1,scale=out_color_matrix=bt709:out_range=tv,format=yuv420p[vout]"
            )

        fade_out_st = max(0.0, duration - 0.35)
        if audio_mode == "original":
            a_filter = (
                f"[0:a]atrim=0:{duration:.2f},asetpts=PTS-STARTPTS,"
                f"loudnorm=I=-16:TP=-1.5:LRA=11,"
                f"afade=t=in:d=0.12,afade=t=out:st={fade_out_st:.2f}:d=0.30,"
                f"aformat=sample_rates=48000:channel_layouts=stereo[aout]"
            )
        else:
            inputs += ["-stream_loop", "-1", "-ss", f"{a.bgm_start:.2f}", "-i", str(bgm_path)]
            a_filter = (
                f"[2:a]atrim=0:{duration:.2f},asetpts=PTS-STARTPTS,"
                f"volume={a.bgm_volume:.2f},"
                f"afade=t=in:d=0.35,afade=t=out:st={max(0.0, duration - 0.8):.2f}:d=0.80,"
                f"aformat=sample_rates=48000:channel_layouts=stereo[aout]"
            )

        cmd = [
            ffmpeg_bin,
            "-y",
            "-loglevel", "error",
            *inputs,
            "-filter_complex", f"{v_filter};{a_filter}",
            "-map", "[vout]",
            "-map", "[aout]",
            "-c:v", "libx264",
            "-profile:v", "high",
            "-level", "4.1",
            "-pix_fmt", "yuv420p",
            "-color_range", "tv",
            "-colorspace", "bt709",
            "-color_primaries", "bt709",
            "-color_trc", "bt709",
            "-r", str(FPS),
            "-crf", "19",
            "-maxrate", "8M",
            "-bufsize", "16M",
            "-c:a", "aac",
            "-b:a", "128k",
            "-ar", "48000",
            "-ac", "2",
            "-t", f"{duration:.2f}",
            "-movflags", "+faststart",
            str(out_path),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0 or not out_path.is_file():
            fail_for_fallback(4, f"ffmpeg 인코딩 실패: {(res.stderr or '').strip()[:300]}")

        source_credit = a.source_credit or url_info.get("uploader", "")
        meta = {
            "out": str(out_path),
            "layout_mode": layout_mode,
            "source_width": info["width"],
            "source_height": info["height"],
            "source_aspect": round(eff_aspect, 3),
            "video_box": box,
            "width": W,
            "height": H,
            "fps": FPS,
            "start": round(start, 2),
            "duration": round(duration, 2),
            "audio_mode": audio_mode,
            "source_mean_db": mean_db,
            "lines": lines,
            "tag": a.tag,
            "subtitle": a.subtitle,
            "source_credit": source_credit,
            "caption_credit_line": f"📸 출처: {source_credit}" if source_credit else "",
            "url_info": url_info,
            "size_mb": round(out_path.stat().st_size / (1024 * 1024), 2),
            "qc_sheet": None if a.no_qc else str(qc_path),
        }

        if not a.no_qc:
            build_qc_sheet(out_path, qc_path, ffmpeg_bin, meta)

        meta_path = out_path.with_suffix(".meta.json")
        meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2))
        print(f"에디토리얼 릴스 완성: {out_path} ({layout_mode}, {duration:.1f}s, {audio_mode}, {meta['size_mb']:.2f}MB)")
        if not a.no_qc:
            print(f"3지점 QC 시트: {qc_path}")


if __name__ == "__main__":
    main()
