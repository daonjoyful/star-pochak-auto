"""
기사 URL에서 저작권 안전 이미지 후보만 자동 선별·다운로드하는 도우미 스크립트.

규칙 (config/brand.json의 copyright_guard 연동):
  1. 차단 매체사(TV조선·연합뉴스·뉴시스·뉴스1·YTN) 크레딧 또는 도메인이 포함된 이미지는 즉시 제외.
  2. 고위험 인물(지드래곤·GD·G-DRAGON·권지용) 키워드가 제목/캡션에 있으면 제외.
  3. '제공 / 소속사 / 공식 / SNS / 인스타그램 / 포스터 / 스틸' 등 공식 배포 크레딧이 확인된 이미지를 최우선 채택.
  4. SSRF 방어(validate_public_url) 적용.

Usage:
  python scripts/fetch_safe_image.py --url "<기사URL>" --out data/feed/2026-12-29/n2_raw.jpg [--allow-uncredited]
"""
from __future__ import annotations

import argparse
import html
import io
import json
import re
import sys
import urllib.request
from pathlib import Path
from urllib.parse import urljoin

from PIL import Image

sys.path.insert(0, str(Path(__file__).parent))
from brand_config import load_brand, validate_public_url  # noqa: E402

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"

_B = load_brand()
_GUARD = _B.get("copyright_guard", {})
BLOCKED_MEDIA = tuple(_GUARD.get("blocked_media", ["TV조선", "TV CHOSUN", "연합뉴스", "연합뉴스TV", "뉴시스", "뉴스1", "YTN"]))
BLOCKED_DOMAINS = tuple(_GUARD.get("blocked_domains", ["yna.co.kr", "yonhapnews.co.kr", "newsis.com", "news1.kr", "ytn.co.kr", "tvchosun.com"]))
HIGH_RISK_SUBJECTS = tuple(_GUARD.get("high_risk_subjects", ["지드래곤", "G-DRAGON", "GD", "권지용"]))
HIGH_RISK_PAT = re.compile(
    "|".join(rf"\b{re.escape(s)}\b" if re.fullmatch(r"[A-Za-z0-9_-]+", s) else re.escape(s) for s in HIGH_RISK_SUBJECTS),
    re.I,
)

SAFE_CREDIT_RE = re.compile(
    r"(제공|소속사|공식|스틸|포스터|프로필|SNS|인스타그램|유튜브|방송\s*캡처\s*아닌|매니지먼트|엔터테인먼트|넷플릭스|디즈니|티빙|웨이브|쿠팡플레이)",
    re.I,
)
BLOCKED_PHOTO_RE = re.compile(
    r"(" + "|".join(re.escape(m) for m in BLOCKED_MEDIA) + r"|게티이미지|gettyimages|로이터|reuters|AP통신|AFP|신화통신)",
    re.I,
)
SKIP_IMG_RE = re.compile(r"(logo|icon|banner|ad_|sprite|blank|avatar|profile_default|reporter|journalist|btn_|button|/a/\d+/\d+/|\.svg$|\.gif$)", re.I)


def fetch_bytes(url: str) -> bytes:
    safe_url = validate_public_url(url)
    req = urllib.request.Request(safe_url, headers={"User-Agent": UA})
    return urllib.request.urlopen(req, timeout=20).read()


def decode_html(raw: bytes) -> str:
    for enc in ("utf-8", "euc-kr", "cp949"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "ignore")


def extract_candidates(page_url: str, page_html: str) -> list[dict]:
    if HIGH_RISK_PAT.search(page_html[:5000]):
        title_m = re.search(r"<title>([\s\S]*?)</title>", page_html, re.I)
        if title_m and HIGH_RISK_PAT.search(title_m.group(1)):
            raise SystemExit("BLOCKED: 기사 제목에 저작권 고위험 인물 키워드가 포함되어 중단합니다.")

    # 기사 본문 전체에서 '(사진=연합뉴스)' 등 차단 매체사 사진 크레딧이 존재하면 보수적으로 전체 차단
    page_plain = html.unescape(re.sub(r"<script[\s\S]*?</script>|<style[\s\S]*?</style>|<[^>]+>", " ", page_html))
    page_credit_hits = re.findall(
        r"(?:사진|이미지|자료)\s*[=:]\s*[^\)\]\n]{0,30}(?:" + "|".join(re.escape(m) for m in BLOCKED_MEDIA) + r")",
        page_plain,
        re.I,
    )
    if page_credit_hits:
        raise SystemExit(f"BLOCKED: 기사 내 차단 매체사 사진 크레딧 감지 ({page_credit_hits[0].strip()})")

    # 기사 본문 내 img 태그와 주변 300자 캡션/크레딧 텍스트 추출
    candidates: list[dict] = []
    seen_urls: set[str] = set()

    for m in re.finditer(r"<img\b[^>]*>", page_html, re.I):
        tag = m.group(0)
        src_m = re.search(r'(?:data-src|data-original|src)\s*=\s*["\']([^"\']+)["\']', tag, re.I)
        if not src_m:
            continue
        img_url = urljoin(page_url, html.unescape(src_m.group(1).strip()))
        if not img_url.startswith(("http://", "https://")) or img_url in seen_urls:
            continue
        if SKIP_IMG_RE.search(img_url):
            continue
        seen_urls.add(img_url)

        alt_m = re.search(r'alt\s*=\s*["\']([^"\']*)["\']', tag, re.I)
        title_m = re.search(r'title\s*=\s*["\']([^"\']*)["\']', tag, re.I)
        around = page_html[max(0, m.start() - 120): min(len(page_html), m.end() + 360)]
        around_txt = html.unescape(re.sub(r"<[^>]+>", " ", around))
        context = " ".join(
            [
                html.unescape(alt_m.group(1)) if alt_m else "",
                html.unescape(title_m.group(1)) if title_m else "",
                around_txt,
            ]
        )
        context = re.sub(r"\s+", " ", context).strip()

        if any(d in img_url.lower() for d in BLOCKED_DOMAINS):
            candidates.append({"url": img_url, "status": "blocked_domain", "credit": context[:180], "score": -100})
            continue
        if BLOCKED_PHOTO_RE.search(context):
            hit = BLOCKED_PHOTO_RE.search(context).group(1)
            candidates.append({"url": img_url, "status": f"blocked_media:{hit}", "credit": context[:180], "score": -100})
            continue
        if HIGH_RISK_PAT.search(context):
            candidates.append({"url": img_url, "status": "blocked_high_risk", "credit": context[:180], "score": -100})
            continue

        credit_m = re.search(r"[\(\[]?\s*(?:사진\s*제공|사진|이미지|자료)\s*[=:|｜│]\s*([^\)\]\n<]{2,40})", context)
        credit_str = credit_m.group(1).strip() if credit_m else ""
        has_safe = bool(SAFE_CREDIT_RE.search(credit_str or context))
        score = 80 if (credit_str and SAFE_CREDIT_RE.search(credit_str)) else (50 if has_safe else 10)
        candidates.append({
            "url": img_url,
            "status": "safe_credited" if score >= 50 else "uncredited",
            "credit": credit_str or context[:120],
            "score": score,
        })

    # og:image 보조 후보 (본문 이미지가 없거나 필터에 안 걸릴 때만)
    og_m = re.search(r'property\s*=\s*["\']og:image["\'][^>]*content\s*=\s*["\']([^"\']+)["\']', page_html, re.I)
    if og_m:
        og_url = urljoin(page_url, html.unescape(og_m.group(1).strip()))
        if og_url not in seen_urls and not any(d in og_url.lower() for d in BLOCKED_DOMAINS):
            # 기사 전체 본문에 차단 매체 사진 표기가 있으면 og:image도 보수적으로 차단
            if not re.search(r"(?:사진|이미지)\s*[=:]\s*[^<\n]{0,20}(?:" + "|".join(re.escape(m) for m in BLOCKED_MEDIA) + r")", page_html, re.I):
                candidates.append({"url": og_url, "status": "uncredited_og", "credit": "og:image", "score": 5})

    candidates.sort(key=lambda x: x["score"], reverse=True)
    return candidates


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True, help="원본 기사 URL")
    ap.add_argument("--out", required=True, help="저장할 이미지 경로 (.jpg)")
    ap.add_argument("--allow-uncredited", action="store_true", help="공식 제공 크레딧이 명시되지 않은 비중복 이미지도 허용")
    ap.add_argument("--min-width", type=int, default=600, help="최소 가로 해상도(px)")
    a = ap.parse_args()

    if any(d in a.url.lower() for d in BLOCKED_DOMAINS):
        raise SystemExit("BLOCKED: 저작권 주의 매체사 도메인 URL입니다.")

    page_html = decode_html(fetch_bytes(a.url))
    cands = extract_candidates(a.url, page_html)

    picked = None
    picked_im = None
    for c in cands:
        if c["score"] < 0:
            print(f"SKIP ({c['status']}): {c['url'][:80]}")
            continue
        if c["score"] < 50 and not a.allow_uncredited:
            continue
        try:
            raw = fetch_bytes(c["url"])
            im = Image.open(io.BytesIO(raw)).convert("RGB")
        except Exception:
            continue
        if im.width < a.min_width or im.height < 400:
            continue
        picked = c
        picked_im = im
        break

    if not picked or picked_im is None:
        raise SystemExit("NO_SAFE_IMAGE: 공식 제공/저작권 안전 이미지를 찾지 못했습니다. 소속사 공식 사진이나 제작사 보도자료를 직접 지정하세요.")

    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    picked_im.save(out, quality=95)
    meta_path = out.with_suffix(".image_meta.json")
    meta = {
        "article_url": a.url,
        "image_url": picked["url"],
        "status": picked["status"],
        "credit": picked["credit"],
        "width": picked_im.width,
        "height": picked_im.height,
    }
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"SAFE IMAGE SAVED: {out} ({picked_im.width}x{picked_im.height}) | status={picked['status']} | credit={picked['credit']}")


if __name__ == "__main__":
    main()
