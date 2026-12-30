"""
24시간 클라우드(GitHub Actions) / 로컬 겸용 @star.pochak 최신 9:16 카드뉴스 릴스 자동 제작·텔레그램 전달 파이프라인.

동작 순서:
  1) headlines.py 실행 → 최신 연예·이슈 기사 수집
  2) 저작권 주의 5개 매체사(TV조선·연합뉴스·뉴시스·뉴스1·YTN), 지드래곤 단독/사진/영상,
     최근 14일 중복 이력(state/delivered_history.json) 자동 제외
  3) 상위 후보 기사 원문 + 저작권 안전 고화질 사진 추출 (사진 크레딧에 주의 매체사 포함 시 자동 탈락)
  4) Gemini API(무료 티어 지원)로 최고 화제성 1건 선정 + 표지/포토캡션/요약3줄/엔딩질문/출처제외 캡션 JSON 생성
  5) star.pochak 5장 하이브리드 슬라이드(news_card + photo_slide + news_points + ending_card) 렌더링
  6) news_reel.py로 16.7초(3.0/3.3/3.3/4.2/2.6s) 9:16 릴스 MP4 변환 (~1~2MB)
  7) caption_lint.py(출처 제외·경고/오류 검증) 통과 후 publish.mjs --deliver --reel-only로 텔레그램 전달
  8) state/delivered_history.json 기록 갱신 (중복 방지 + GitHub 60일 크론 유지)

Usage:
  python scripts/auto_reel_pipeline.py [--dry-run] [--max-candidates 5]
"""
from __future__ import annotations

import argparse
import html as html_lib
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from brand_config import load_brand  # noqa: E402

KST = timezone(timedelta(hours=9))
BRAND = load_brand()
GUARD = BRAND.get("copyright_guard", {})
BLOCKED_MEDIA = [s.lower() for s in GUARD.get("blocked_media", ["TV조선", "TV CHOSUN", "연합뉴스", "연합뉴스TV", "뉴시스", "뉴스1", "YTN"])]
BLOCKED_DOMAINS = [s.lower() for s in GUARD.get("blocked_domains", ["yna.co.kr", "yonhapnews.co.kr", "newsis.com", "news1.kr", "ytn.co.kr", "tvchosun.com"])]
HIGH_RISK = [s.lower() for s in GUARD.get("high_risk_subjects", ["지드래곤", "G-DRAGON", "GD", "권지용"])]
HISTORY_FILE = ROOT / "state" / "delivered_history.json"


def load_dotenv_fallback() -> None:
    env_path = ROOT / ".env"
    if not env_path.exists():
        return
    for raw in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k, v = k.strip(), v.strip().strip('"').strip("'")
        if k and k not in os.environ:
            os.environ[k] = v


def load_history() -> list[dict]:
    if not HISTORY_FILE.exists():
        return []
    try:
        return json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
    except Exception:
        return []


def save_history(items: list[dict]) -> None:
    HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
    HISTORY_FILE.write_text(json.dumps(items[-120:], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def tokenize_ko(text: str) -> set[str]:
    words = re.findall(r"[가-힣A-Za-z0-9]{2,}", text)
    stop = {"오늘", "공개", "화제", "방송", "예능", "배우", "가수", "결국", "이유", "근황", "공식", "단독", "이슈", "스타", "뉴스"}
    return {w.lower() for w in words if w not in stop}


def is_duplicate(title: str, url: str, history: list[dict]) -> bool:
    t_toks = tokenize_ko(title)
    for h in history[-40:]:
        if url and h.get("url") == url:
            return True
        prev_toks = tokenize_ko(h.get("title", "")) | {k.lower() for k in h.get("keywords", [])}
        overlap = t_toks & prev_toks
        if len(overlap) >= 2:
            return True
    return False


def has_blocked_text(text: str) -> bool:
    low = text.lower()
    if any(b in low for b in BLOCKED_MEDIA):
        return True
    if any(d in low for d in BLOCKED_DOMAINS):
        return True
    return False


def has_high_risk(text: str) -> bool:
    low = text.lower()
    for s in HIGH_RISK:
        if re.fullmatch(r"[a-z0-9_-]+", s):
            if re.search(rf"\b{re.escape(s)}\b", low):
                return True
        elif s in low:
            return True
    return False


def http_get(url: str, referer: str = "", timeout: int = 12) -> bytes:
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    }
    if referer:
        headers["Referer"] = referer
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def decode_html(raw: bytes) -> str:
    for enc in ("utf-8", "cp949", "euc-kr"):
        try:
            return raw.decode(enc)
        except Exception:
            continue
    return raw.decode("utf-8", errors="ignore")


def strip_html(s: str) -> str:
    s = re.sub(r"<script[^>]*>.*?</script>|<style[^>]*>.*?</style>", " ", s, flags=re.S | re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", html_lib.unescape(s)).strip()


def extract_article_and_images(url: str) -> tuple[str, list[str]]:
    """안전한 기사 본문과 고화질 원본 이미지 URL 목록을 추출한다."""
    raw = http_get(url)
    h = decode_html(raw)
    body = ""
    img_urls: list[str] = []

    if "chosun.com" in url:
        m = re.search(r"Fusion\.globalContent=(\{.*?\});", h)
        if m:
            gc = json.loads(m.group(1))
            paras = []
            for el in gc.get("content_elements", []):
                if el.get("type") == "text":
                    paras.append(strip_html(el.get("content", "")))
                elif el.get("type") == "image" and el.get("url"):
                    img_urls.append(el["url"])
            body = "\n".join(p for p in paras if p)
            if not img_urls:
                img_urls = list(dict.fromkeys(re.findall(r"https://cloudfront-ap-northeast-1\.images\.arcpublishing\.com/chosun/[A-Z0-9]+\.(?:jpg|JPG|jpeg|png)", m.group(1))))
    elif "news.sbs.co.kr" in url:
        m = re.search(r'itemprop="articleBody"[^>]*>(.*?)</div>\s*<div', h, re.S) or re.search(r'class="main_text"[^>]*>(.*?)</div>', h, re.S)
        body = strip_html(m.group(1)) if m else strip_html(h)[:2000]
        raw_imgs = re.findall(r"https://img\.sbs\.co\.kr/newsnet/[^\s\"'<>]+?\.(?:jpg|jpeg|png)", h, re.I)
        img_urls = [u for u in dict.fromkeys(raw_imgs) if "_300." not in u and "_16v9." not in u and "thumb" not in u.lower()]
        if not img_urls:
            img_urls = [u for u in dict.fromkeys(raw_imgs) if "_1280." in u or "_16v9." in u]
    elif "sports.donga.com" in url:
        m = re.search(r'class="news_view"[^>]*>(.*?)class="view_bottom"', h, re.S) or re.search(r'itemprop="articleBody"[^>]*>(.*?)</section>', h, re.S)
        if m:
            body = strip_html(m.group(1))
        else:
            ps = [strip_html(p) for p in re.findall(r"<p[^>]*>(.*?)</p>", h, re.S)]
            body = "\n".join(p for p in ps if len(p) > 25 and "Copyright" not in p)
        raw_imgs = re.findall(r"https://dimg\.donga\.com/wps/SPORTS/IMAGE/[^\s\"'<>]+?\.(?:jpg|jpeg|png)", h, re.I)
        img_urls = [u for u in dict.fromkeys(raw_imgs) if "/a/" not in u]
    elif "news.nate.com" in url:
        m = re.search(r'id="realArtcContents"[^>]*>(.*?)(?:<div[^>]+id="articeBottom"|<!-- //기사본문 -->|<script)', h, re.S)
        chunk = m.group(1) if m else h
        body = strip_html(chunk)
        raw_imgs = re.findall(r"(?:https?:)?//news\.nateimg\.co\.kr/orgImg/[^\s\"'<>]+?\.(?:jpg|jpeg|png)", chunk, re.I)
        img_urls = [("https:" + u if u.startswith("//") else u) for u in dict.fromkeys(raw_imgs)]
    else:
        body = strip_html(h)[:2200]
        raw_imgs = re.findall(r'property="og:image"\s+content="([^"]+)"', h, re.I)
        img_urls = list(dict.fromkeys(raw_imgs))

    # 기사 본문·이미지 크레딧에 5개 주의 매체사나 지드래곤이 포함되면 즉시 제외
    if has_blocked_text(body) or has_high_risk(body):
        return "", []
    # 포토 크레딧 패턴 검사 (사진=연합뉴스 등)
    if any(b in h.lower() for b in ("사진=연합뉴스", "사진=뉴시스", "사진=뉴스1", "사진=ytn", "사진=tv조선", "연합뉴스 제공", "뉴시스 제공", "뉴스1 제공")):
        return "", []

    return body[:2600], img_urls[:4]


def is_visually_duplicate(im: Image.Image, existing_sigs: list[list[int]]) -> bool:
    sig = list(im.convert("L").resize((8, 8), Image.BILINEAR).tobytes())
    for prev in existing_sigs:
        diff = sum(abs(a - b) for a, b in zip(sig, prev)) / len(sig)
        if diff < 10.0:
            return True
    existing_sigs.append(sig)
    return False


def download_valid_images(img_urls: list[str], referer: str, out_dir: Path, prefix: str) -> list[Path]:
    saved: list[Path] = []
    sigs: list[list[int]] = []
    for idx, iu in enumerate(img_urls, 1):
        try:
            data = http_get(iu, referer=referer, timeout=10)
            im = Image.open(BytesIO(data)).convert("RGB")
            w, h = im.size
            if max(w, h) < 480 or min(w, h) < 300:
                continue
            if is_visually_duplicate(im, sigs):
                continue
            p = out_dir / f"{prefix}_img{idx}.jpg"
            im.save(p, quality=95)
            saved.append(p)
            if len(saved) >= 3:
                break
        except Exception:
            continue
    return saved


def call_gemini(candidates: list[dict]) -> dict:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY 환경변수가 설정되지 않았습니다.")

    cand_summary = []
    for i, c in enumerate(candidates):
        cand_summary.append(
            f"[후보 {i}]\n"
            f"- 제목: {c['title']}\n"
            f"- 사진 수: {len(c['images'])}장\n"
            f"- 본문:\n{c['body'][:1400]}\n"
        )

    prompt = f"""당신은 한국 인기 인스타그램 연예·이슈 매거진 '@star.pochak (엔터 포착)'의 수석 에디터입니다.
아래 저작권 검증을 통과한 최신 기사 후보들 중 **인스타그램 릴스(비팔로워 추천·저장·공유·댓글 반응)**에서 가장 터질 1건을 고르고, 5장 하이브리드 카드뉴스 릴스 제작용 JSON을 작성하세요.

[절대 금지 규칙]
1. 캡션(caption) 하단에 '출처:', '사진 출처:', '기준:' 같은 출처 표기 줄을 절대 넣지 마세요.
2. TV조선, 연합뉴스, 뉴시스, 뉴스1, YTN 및 지드래곤(GD, 권지용)은 절대 언급하거나 해시태그에 넣지 마세요.
3. 상투어(귀추가 주목, 눈길을 끈다, 이목이 집중, 화제다, 관심이 쏠린다, 갑론을박, 충격, 경악, 결국, 알고 보니, 무엇보다, 뿐만 아니라, 한편, 이처럼)를 쓰지 마세요.
4. 루머·단정 표현 금지. 기사에 확인된 사실만 자연스러운 한국어 기사체로 쓰세요.
5. 캡션 규칙:
   - 첫 줄: 호기심을 끄는 의문형·반전 훅 한 줄 (55자 이내, 이모지·해시태그·인사말로 시작 금지)
   - 본문: 3개 짧은 문단 (문단당 2~3문장, 전체 450~750자)
   - 마지막 본문 줄: 독자에게 가볍게 묻는 질문 한 문장 + "매일 3번 가장 빠른 연예·이슈 릴스를 포착해 드립니다. @star.pochak 팔로우해 두세요." (주의: '댓글'이라는 단어는 쓰지 말고 '팔로우' 행동 요청 1개만 유지!)
   - 해시태그: 맨 아래 정확히 5개 (구체적 인물·프로그램·키워드, #좋아요 #팔로우 #뉴스 #속보 #이슈 #엔터포착 금지)

[후보 목록]
{chr(10).join(cand_summary)}

반드시 아래 JSON 형식으로만 응답하세요:
{{
  "candidate_index": 0,
  "tag": "2~6자 카테고리 배지 (예: 예능 화제, 스타 비하인드, SNS 화제)",
  "cover_lines": [
    "표지 1줄 (10~14자)",
    "표지 2줄 [핵심강조구문] 포함 (10~14자)",
    "표지 3줄 (10~14자)"
  ],
  "hook": "릴스 상단 한 줄 훅 (28자 이내)",
  "photo_captions": [
    "2번 장 사진 아래 한 줄 설명 (26자 이내)",
    "3번 장 사진 아래 한 줄 설명 (26자 이내)"
  ],
  "points_label": "4번 장 소제목 태그 (4~6자, 예: 핵심 정리, 사건 전말)",
  "points_title": "4번 장 제목 (16자 이내)",
  "points": [
    "핵심 사실 1 (38~52자)",
    "핵심 사실 2 (38~52자)",
    "핵심 사실 3 (38~52자)"
  ],
  "ending_question": "5번 엔딩 카드 하단 가벼운 질문 한 줄 (32자 이내)",
  "caption": "완성된 인스타그램 캡션 전문 (출처 줄 없음, 해시태그 5개 포함)",
  "music_hint": "추천 인스타 트렌딩 음원 무드 한 줄",
  "keywords": ["핵심키워드1", "핵심키워드2", "핵심키워드3"]
}}"""

    body = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.5,
            "responseMimeType": "application/json",
        },
    }).encode("utf-8")

    import time as _time
    errs = []
    for model in ("gemini-2.5-flash", "gemini-flash-latest", "gemini-2.5-flash-lite", "gemini-flash-lite-latest"):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
        for attempt in range(2):
            req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=60) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                text = data["candidates"][0]["content"]["parts"][0]["text"]
                text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.S)
                print(f"  [Gemini OK] model={model}")
                return json.loads(text)
            except Exception as e:
                errs.append(f"{model}#{attempt+1}: {e}")
                _time.sleep(3)
    raise RuntimeError("Gemini API 호출 실패: " + " | ".join(errs))


def frame_cover_image(src_path: Path, out_path: Path) -> None:
    """가로/세로 어떤 원본이든 얼굴·상단 구도가 제목 스크림에 가리지 않게 1080x1350으로 자연스럽게 배치."""
    im = Image.open(src_path).convert("RGB")
    w, h = im.size
    ratio = w / h
    if ratio >= 0.95:
        # 가로/정방형 사진: 상단 1080폭으로 맞추고 하단 스크림 영역은 부드러운 반전 블러로 자연스럽게 채움
        nw = 1080
        nh = int(round(h * nw / w))
        if nh < 760:
            scale = 760 / h
            rw, rh = int(round(w * scale)), 760
            res = im.resize((rw, rh), Image.LANCZOS)
            x0 = max(0, (rw - 1080) // 2)
            top = res.crop((x0, 0, x0 + 1080, rh))
        else:
            top = im.resize((nw, nh), Image.LANCZOS).crop((0, 0, 1080, min(nh, 920)))
        canvas = Image.new("RGB", (1080, 1350), (14, 15, 20))
        th = top.height
        ext = top.crop((0, max(0, th - 160), 1080, th)).transpose(Image.FLIP_TOP_BOTTOM)
        ext = ext.resize((1080, max(1, 1350 - th + 30)), Image.LANCZOS).filter(ImageFilter.GaussianBlur(28))
        canvas.paste(ext, (0, th - 30))
        canvas.paste(top, (0, 0))
        canvas.save(out_path, quality=95)
    else:
        # 세로 사진: 상단 중심 크롭으로 1080x1350 맞춤
        scale = max(1080 / w, 1350 / h)
        rw, rh = int(round(w * scale)), int(round(h * scale))
        res = im.resize((rw, rh), Image.LANCZOS)
        x0 = max(0, (rw - 1080) // 2)
        y0 = max(0, min(int((rh - 1350) * 0.15), rh - 1350))
        res.crop((x0, y0, x0 + 1080, y0 + 1350)).save(out_path, quality=95)


def sanitize_caption(cap: str, hook: str = "") -> str:
    """출처 줄·첫 줄 길이·과다 해시태그 등 린트 위반 요소를 자동 보정한다."""
    lines = []
    for ln in cap.strip().splitlines():
        if re.match(r"^\s*(출처|사진\s*출처|자료\s*출처|사진제공|기준)\s*[:=]", ln):
            continue
        lines.append(ln)
    text = "\n".join(lines).strip()
    text = re.sub(r"\n{3,}", "\n\n", text)
    # 첫 줄이 58자 초과면 짧은 훅 한 줄을 최상단에 분리 삽입
    first_line = text.split("\n")[0].strip() if text else ""
    if hook and len(first_line) > 58:
        h_line = hook.strip()
        if not h_line.endswith(("?", "!", ".")):
            h_line += "?"
        text = f"{h_line}\n\n{text}"
    # 해시태그 최대 5개 강제
    tags = re.findall(r"#[^\s#]+", text)
    if len(tags) > 5:
        for t in tags[5:]:
            text = re.sub(rf"\s*{re.escape(t)}(?=\s|$)", "", text)
    # 팔로우 한 줄 보장
    handle = BRAND["handle"]
    if handle not in text and "팔로우" not in text:
        parts = text.rsplit("\n\n", 1)
        follow = f"매일 3번 가장 빠른 연예·이슈 릴스를 포착해 드립니다. {handle} 팔로우해 두세요."
        if len(parts) == 2 and parts[1].strip().startswith("#"):
            text = f"{parts[0]}\n\n{follow}\n\n{parts[1]}"
        else:
            text = f"{text}\n\n{follow}"
    return text.strip() + "\n"


def run_cmd(cmd: list[str], cwd: Path = ROOT, check: bool = True) -> subprocess.CompletedProcess:
    print(">>", " ".join(str(x) for x in cmd[:6]), ("..." if len(cmd) > 6 else ""))
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if r.stdout.strip():
        print(r.stdout.strip())
    if r.stderr.strip():
        print("STDERR:", r.stderr.strip())
    if check and r.returncode != 0:
        raise RuntimeError(f"명령 실패({r.returncode}): {cmd[0]}")
    return r


def next_post_number(feed_dir: Path) -> int:
    nums = []
    if feed_dir.exists():
        for p in feed_dir.iterdir():
            m = re.match(r"^n(\d+)[_.]", p.name)
            if m:
                nums.append(int(m.group(1)))
    return max(nums, default=0) + 1


def main() -> None:
    load_dotenv_fallback()
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="텔레그램 전송 및 이력 저장 생략")
    ap.add_argument("--max-candidates", type=int, default=5)
    a = ap.parse_args()

    today = datetime.now(KST).strftime("%Y-%m-%d")
    feed_dir = ROOT / "data" / "feed" / today
    feed_dir.mkdir(parents=True, exist_ok=True)
    num = next_post_number(feed_dir)
    print(f"=== @star.pochak 클라우드 릴스 자동 파이프라인 ({today} / n{num}) ===")

    # 1) 최신 헤드라인 수집
    run_cmd([sys.executable, str(ROOT / "scripts" / "headlines.py")])
    hl_path = feed_dir / "headlines.json"
    raw_hl = json.loads(hl_path.read_text(encoding="utf-8"))
    items = raw_hl if isinstance(raw_hl, list) else raw_hl.get("items") or raw_hl.get("headlines") or []

    # 2) 저작권·지드래곤·중복 필터링 후 안전 원문+고화질 사진 후보 확보
    history = load_history()
    candidates: list[dict] = []
    seen_urls: set[str] = set()
    for it in items:
        title = str(it.get("title", "")).strip()
        url = str(it.get("url") or it.get("link") or "").strip()
        if not title or not url or url in seen_urls:
            continue
        if title.startswith("[사진]") or title.startswith("[포토]"):
            continue
        if has_blocked_text(title) or has_blocked_text(url) or has_high_risk(title):
            continue
        if is_duplicate(title, url, history):
            continue
        # 연예·방송 안전 매체 우선 (SBS, 스포츠동아, 조선일보, 네이트 연예)
        if not any(d in url for d in ("news.sbs.co.kr", "sports.donga.com", "chosun.com", "news.nate.com")):
            continue
        seen_urls.add(url)
        try:
            body, img_urls = extract_article_and_images(url)
            if len(body) < 180 or not img_urls:
                continue
            imgs = download_valid_images(img_urls, url, feed_dir, f"cand{len(candidates)}")
            if not imgs:
                continue
            candidates.append({
                "title": title,
                "url": url,
                "body": body,
                "images": imgs,
            })
            print(f"  [후보 {len(candidates)-1}] 사진 {len(imgs)}장 | {title}")
            if len(candidates) >= a.max_candidates:
                break
        except Exception as e:
            print(f"  [스킵] {title[:30]} ({e})")
            continue

    if not candidates:
        raise RuntimeError("저작권 안전 + 고화질 사진 조건을 충족하는 신규 후보 기사를 찾지 못했습니다.")

    # 3) Gemini로 최적 1건 선정 및 에디토리얼 JSON 생성
    plan = call_gemini(candidates)
    idx = int(plan.get("candidate_index", 0))
    if not (0 <= idx < len(candidates)):
        idx = 0
    chosen = candidates[idx]
    print(f"=== 선정 완료: {chosen['title']} (사진 {len(chosen['images'])}장) ===")

    # 4) 5장 하이브리드 슬라이드 제작 (표지 + 포토 1~2장 + 핵심정리 + 팔로우 엔딩)
    cover_framed = feed_dir / f"n{num}_framed.jpg"
    frame_cover_image(chosen["images"][0], cover_framed)

    cover_lines = [str(x).strip() for x in (plan.get("cover_lines") or []) if str(x).strip()][:3]
    if len(cover_lines) < 2:
        cover_lines = [chosen["title"][:13], f"[{chosen['title'][13:25]}]", "지금 바로 확인"]
    big_text = "|".join(cover_lines)

    feed_jpg = feed_dir / f"n{num}_feed.jpg"
    card_cmd = [
        sys.executable, str(ROOT / "scripts" / "news_card.py"),
        "--still", "--aspect", "4:5",
        "--media", str(cover_framed),
        "--tag", str(plan.get("tag") or "연예 이슈")[:8],
        "--big", big_text,
        "--accent-line", "0",
        "--out", str(feed_jpg),
    ]
    if len(chosen["images"]) >= 2:
        card_cmd += ["--inset", str(chosen["images"][1]), "--inset-side", "right"]
    run_cmd(card_cmd)

    # 포토 슬라이드 (사진 2장 이상이면 2장, 1장이면 1장 — 총 4~5장 구성)
    photo_imgs = chosen["images"][1:3] if len(chosen["images"]) >= 2 else [chosen["images"][0]]
    photo_caps = [str(x).strip() for x in (plan.get("photo_captions") or [])]
    total_slides = 1 + len(photo_imgs) + 2  # 표지 + 포토들 + 핵심요약 + 엔딩
    slide_paths: list[Path] = [feed_jpg]

    page_idx = 2
    for pi, pimg in enumerate(photo_imgs):
        out_p = feed_dir / f"n{num}_p{page_idx - 1}.jpg"
        cap_txt = photo_caps[pi] if pi < len(photo_caps) and photo_caps[pi] else chosen["title"][:26]
        run_cmd([
            sys.executable, str(ROOT / "scripts" / "photo_slide.py"),
            "--media", str(pimg),
            "--caption", cap_txt,
            "--page", f"{page_idx}/{total_slides}",
            "--out", str(out_p),
        ])
        slide_paths.append(out_p)
        page_idx += 1

    # 핵심 정리 카드
    pts_out = feed_dir / f"n{num}_p{page_idx - 1}.jpg"
    pts = [str(x).strip() for x in (plan.get("points") or []) if str(x).strip()][:3]
    if not pts:
        pts = [chosen["title"], "최신 확인 내용을 한눈에 정리했습니다."]
    pts_cmd = [
        sys.executable, str(ROOT / "scripts" / "news_points.py"),
        "--label", str(plan.get("points_label") or "핵심 정리")[:8],
        "--title", str(plan.get("points_title") or chosen["title"][:16]),
        "--page", f"{page_idx}/{total_slides}",
        "--out", str(pts_out),
    ]
    for pt in pts:
        pts_cmd += ["--point", pt]
    run_cmd(pts_cmd)
    slide_paths.append(pts_out)
    page_idx += 1

    # 시그니처 팔로우 엔딩 카드
    end_out = feed_dir / f"n{num}_p{page_idx - 1}.jpg"
    run_cmd([
        sys.executable, str(ROOT / "scripts" / "ending_card.py"),
        "--question", str(plan.get("ending_question") or "이 소식 어떻게 보셨나요? 의견을 들려주세요!"),
        "--out", str(end_out),
    ])
    slide_paths.append(end_out)

    # 5) 9:16 릴스 변환 (news_reel.py 기본 3.0 / 3.3 / 3.3 / 4.2 / 2.6s → 약 16.7초, ~1~2MB)
    hook_txt = str(plan.get("hook") or chosen["title"][:30])[:34]
    (feed_dir / f"n{num}_hook.txt").write_text(hook_txt + "\n", encoding="utf-8")
    reel_mp4 = feed_dir / f"n{num}_reel.mp4"
    run_cmd([
        sys.executable, str(ROOT / "scripts" / "news_reel.py"),
        "--hook", hook_txt,
        "--out", str(reel_mp4),
        *[str(p) for p in slide_paths],
    ])

    # 6) 캡션 저장 및 린트 검증 (출처 표시 제외 강제)
    cap_path = feed_dir / f"n{num}_caption.txt"
    clean_cap = sanitize_caption(str(plan.get("caption") or ""), hook=hook_txt)
    cap_path.write_text(clean_cap, encoding="utf-8")
    lint = run_cmd([sys.executable, str(ROOT / "scripts" / "caption_lint.py"), str(cap_path), "--fix"], check=False)
    if lint.returncode != 0:
        raise RuntimeError(f"caption_lint 실패:\n{lint.stdout}\n{lint.stderr}")

    if a.dry_run:
        print(f"[DRY-RUN 완료] 릴스={reel_mp4} ({round(reel_mp4.stat().st_size / 1024 / 1024, 2)}MB), 슬라이드={len(slide_paths)}장")
        return

    # 7) 텔레그램 전달 (자동 발행 절대 금지, --deliver --reel-only)
    music_hint = str(plan.get("music_hint") or "트렌디한 K-POP · 밝은 예능 브금 (무음 릴스이므로 인스타 트렌딩 음원 100% 볼륨 추천)")
    run_cmd([
        "node", str(ROOT / "scripts" / "publish.mjs"),
        "--dir", str(feed_dir),
        "--n", str(num),
        "--deliver", "--reel-only",
        "--music", music_hint,
    ])

    # 8) 중복 방지 이력 저장
    history.append({
        "date": today,
        "delivered_at": datetime.now(KST).isoformat(timespec="seconds"),
        "title": chosen["title"],
        "url": chosen["url"],
        "hook": hook_txt,
        "keywords": [str(k) for k in (plan.get("keywords") or [])[:5]],
    })
    save_history(history)
    print(f"=== 완료: {today} n{num} 릴스 텔레그램 전달 및 이력 저장 성공 ===")


if __name__ == "__main__":
    main()
