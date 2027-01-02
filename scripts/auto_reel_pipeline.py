"""
24시간 클라우드(GitHub Actions) / 로컬 겸용 @star.pochak 최신 9:16 카드뉴스 릴스 자동 제작·텔레그램 전달 파이프라인.

v3 품질 강화(2027-01-02):
  - 네이트 연예(실시간 인기 랭킹) + SBS·스포츠동아·조선일보 연예 균형 스캔 (최대 12후보)
  - 연예 100%: 논란·사생활·폭로·의혹 등 차단어(config/brand.json topic_policy.blocklist)는 제목·원고에서 제외
  - 톱스타·인기 예능·구체적 발언/반전 이슈 최우선 선정 (무명 PR·단순 표창·홍보 보도자료 배제)
  - 표지·첫 줄 훅: 실제 발언 인용("...") 또는 반전/질문 훅 필수 — "…전해졌습니다/…밝혔습니다" 요약문 금지
  - 포인트 카드 3줄: 한 줄 14~28자(최대 30자), 엔딩 질문 16자 이내
  - 캡션: 200~400자, 한 문장 한 줄 5~8줄 (훅 → 핵심 사실 → 저장할 이유 → 댓글 질문 1개 → 팔로우 안내 → 해시태그 4~5개)
  - 품질 게이트 미달 시 Gemini 자동 재작성(1회) 후 caption_lint.py 통과 확인
  - 게시: config/brand.json publishing.reel_auto_publish=true 이고 자동 게시 자격증명(IG·R2·Cloudflare)이
    모두 있으면 인스타그램 릴스로 완전 자동 게시(안전 잠금 통과 시에만) + 텔레그램 확인 알림.
    설정이 꺼져 있거나 자격증명이 없거나 게시에 실패하면 지금처럼 텔레그램 수동 업로드용으로 전달한다.

Usage:
  python scripts/auto_reel_pipeline.py [--dry-run] [--max-candidates 10]
"""
from __future__ import annotations

import argparse
import html as html_lib
import json
import os
import re
import subprocess
import sys
import time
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
BANNED_VAGUE_COVER = ["소속사의 단호한 입장", "논란의 전말", "화제의 중심", "이목이 집중", "관심이 쏠", "눈길을 끌"]
TOPIC_POLICY = BRAND.get("topic_policy", {})
CONTROVERSY_BLOCKLIST = tuple(TOPIC_POLICY.get("blocklist") or (
    "사생활", "폭로", "불륜", "성범죄", "성폭행", "폭행", "마약", "음주운전", "사기", "피소",
    "채무", "이혼", "학폭", "학교폭력", "의혹", "논란", "고소", "재판",
))
SUMMARY_END_RE = re.compile(
    r"(전해졌습니다|전해졌다|밝혔습니다|밝혔다|전했습니다|전했다|보도했습니다|보도했다"
    r"|알려졌습니다|알려졌다|소식이\s*전해\S*|습니다|입니다)[.!…]?\s*$"
)
QUOTE_CHARS = ('"', "'", "“", "”", "‘", "’", "「", "」")
COMMENT_ASK_RE = re.compile(r"댓글|의견|어느\s*쪽|찬반|골라|투표|남겨")
# 완전 자동 게시에 필요한 자격증명(환경변수, GitHub Actions secrets와 같은 이름).
# 모두 있을 때만 자동 게시하고, 하나라도 없으면 텔레그램 수동 전달로 안전하게 남긴다.
REEL_PUBLISH_ENV_KEYS = (
    "IG_USER_ID",
    "IG_ACCESS_TOKEN",
    "R2_BUCKET",
    "R2_PUBLIC_BASE",
    "CLOUDFLARE_API_TOKEN",
    "CLOUDFLARE_ACCOUNT_ID",
)


def reel_auto_publish_enabled(env: dict | None = None) -> bool:
    """릴스 완전 자동 발행을 시도할지 결정한다.
    config/brand.json publishing.reel_auto_publish=true + 자동 게시 자격증명이 모두 있을 때만 True.
    """
    if not bool(BRAND.get("publishing", {}).get("reel_auto_publish", False)):
        return False
    source = os.environ if env is None else env
    return all(str(source.get(key, "")).strip() for key in REEL_PUBLISH_ENV_KEYS)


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
    stop = {"오늘", "공개", "화제", "방송", "예능", "배우", "가수", "결국", "이유", "근황", "공식", "단독", "이슈", "스타", "뉴스", "소속사"}
    return {w.lower() for w in words if w not in stop}


def is_duplicate(title: str, url: str, history: list[dict]) -> bool:
    t_toks = tokenize_ko(title)
    for h in history[-40:]:
        if url and h.get("url") == url:
            return True
        prev_toks = tokenize_ko(h.get("title", "")) | {k.lower() for k in h.get("keywords", [])}
        if len(t_toks & prev_toks) >= 2:
            return True
    return False


def has_blocked_text(text: str) -> bool:
    low = text.lower()
    return any(b in low for b in BLOCKED_MEDIA) or any(d in low for d in BLOCKED_DOMAINS)


def has_high_risk(text: str) -> bool:
    low = text.lower()
    for s in HIGH_RISK:
        if re.fullmatch(r"[a-z0-9_-]+", s):
            if re.search(rf"\b{re.escape(s)}\b", low):
                return True
        elif s in low:
            return True
    return False


def find_controversy(text: str) -> list[str]:
    t = text or ""
    return list(dict.fromkeys(w for w in CONTROVERSY_BLOCKLIST if w in t))


def has_hook_signal(line: str) -> bool:
    """실제 발언 인용("...") 또는 물음표(?) 반전/질문 훅인지 확인한다."""
    return any(q in (line or "") for q in QUOTE_CHARS) or "?" in (line or "")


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
        body = strip_html(m.group(1)) if m else strip_html(h)[:2400]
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
        body = strip_html(h)[:2400]
        raw_imgs = re.findall(r'property="og:image"\s+content="([^"]+)"', h, re.I)
        img_urls = list(dict.fromkeys(raw_imgs))

    # 기사 본문·이미지 크레딧에 5개 주의 매체사나 지드래곤이 포함되면 즉시 제외
    if has_blocked_text(body) or has_high_risk(body):
        return "", []
    if any(b in h.lower() for b in ("사진=연합뉴스", "사진=뉴시스", "사진=뉴스1", "사진=ytn", "사진=tv조선", "연합뉴스 제공", "뉴시스 제공", "뉴스1 제공")):
        return "", []

    return body[:3200], img_urls[:5]


def is_visually_duplicate(im: Image.Image, existing_sigs: list[list[int]]) -> bool:
    sig = list(im.convert("L").resize((8, 8), Image.BILINEAR).tobytes())
    for prev in existing_sigs:
        diff = sum(abs(a - b) for a, b in zip(sig, prev)) / len(sig)
        if diff < 11.0:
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


def _gemini_json(prompt: str) -> dict:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY 환경변수가 설정되지 않았습니다.")

    body = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.45,
            "responseMimeType": "application/json",
        },
    }).encode("utf-8")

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
                errs.append(f"{model}#{attempt + 1}: {e}")
                time.sleep(3)
    raise RuntimeError("Gemini API 호출 실패: " + " | ".join(errs))


def validate_plan(plan: dict, chosen: dict) -> list[str]:
    """에디토리얼 핵심 정보·훅·캡션 분량·구체성 품질 게이트."""
    issues: list[str] = []
    cover_lines = [str(x).strip() for x in (plan.get("cover_lines") or []) if str(x).strip()]
    cover_joined = " ".join(cover_lines)
    hook = str(plan.get("hook") or "").strip()
    points = [str(x).strip() for x in (plan.get("points") or []) if str(x).strip()]
    ending_question = str(plan.get("ending_question") or "").strip()
    cap = str(plan.get("caption") or "").strip()
    cap_no_tags = re.sub(r"#[^\s#]+", "", cap).strip()
    body_lines = [ln.strip() for ln in cap.split("\n") if ln.strip() and not ln.strip().startswith("#")]
    first = body_lines[0] if body_lines else ""

    if len(cover_lines) < 3:
        issues.append("cover_lines는 반드시 3줄이어야 합니다.")
    if "[" not in cover_joined or "]" not in cover_joined:
        issues.append("cover_lines 2번째 줄에 핵심 키워드 [강조] 대괄호가 빠져 있습니다.")
    for v in BANNED_VAGUE_COVER:
        if v in cover_joined:
            issues.append(f"표지에 추상적 문구('{v}') 대신 구체적 실명·발언·숫자·사건 핵심을 넣으세요.")
    if SUMMARY_END_RE.search(cover_joined):
        issues.append("표지가 '…전해졌습니다/…밝혔습니다' 뉴스 요약문으로 끝납니다. 실제 발언 인용 또는 반전/질문 훅으로 바꾸세요.")
    if not has_hook_signal(cover_joined):
        issues.append("표지에 실제 발언 인용(\"...\")이나 물음표(?) 반전 훅이 없습니다.")

    # 표지에 기사 제목의 핵심 고유명사/키워드가 최소 1개 이상 포함되어야 함
    title_toks = tokenize_ko(chosen["title"])
    if title_toks and not any(t in cover_joined.lower() for t in title_toks):
        issues.append(f"표지에 기사 핵심 인물/주제어({', '.join(list(title_toks)[:4])})가 빠져 있습니다.")

    if not hook:
        issues.append("hook(릴스 상단 한 줄 훅)이 비어 있습니다. 실제 발언 인용 또는 반전/질문으로 쓰세요.")
    else:
        if SUMMARY_END_RE.search(hook):
            issues.append("hook이 뉴스 요약문('…전해졌습니다/…밝혔습니다')으로 끝납니다. 실제 발언 인용 또는 반전/질문 훅으로 바꾸세요.")
        if not has_hook_signal(hook):
            issues.append("hook에 실제 발언 인용(\"...\")이나 물음표(?) 반전 훅이 없습니다.")

    if len(points) < 3:
        issues.append("points(4번 장 핵심 정리)는 반드시 구체적 사실 3줄이어야 합니다.")
    else:
        if any(len(p) < 12 for p in points):
            issues.append("points 각 항목이 너무 짧습니다. 발단→발언/반전→결과를 한 줄 14~28자(최대 30자)로 쓰세요.")
        if any(len(p) > 30 for p in points):
            issues.append("points 각 항목이 30자를 넘습니다. 한 줄 14~28자(최대 30자)로 짧게 줄이세요.")
        if any(SUMMARY_END_RE.search(p) for p in points):
            issues.append("points가 뉴스 요약문('…전해졌습니다/…밝혔습니다')으로 끝납니다. 사실 중심으로 다시 쓰세요.")

    if not ending_question:
        issues.append("ending_question(엔딩 카드 질문)이 비어 있습니다. 16자 이내 질문으로 쓰세요.")
    elif len(ending_question) > 16:
        issues.append(f"ending_question이 {len(ending_question)}자입니다. 16자 이내 짧은 질문으로 쓰세요.")

    # 캡션: 200~400자 · 한 문장 한 줄 5~8줄
    cap_len = len(re.sub(r"\s+", " ", cap_no_tags))
    if cap_len < 200:
        issues.append(f"캡션 본문이 {cap_len}자로 너무 짧습니다. 해시태그 제외 200~400자로 쓰세요.")
    elif cap_len > 400:
        issues.append(f"캡션 본문이 {cap_len}자로 깁니다. 해시태그 제외 200~400자로 줄이세요.")
    if not (5 <= len(body_lines) <= 8):
        issues.append(f"캡션 본문이 {len(body_lines)}줄입니다. 한 문장 한 줄 5~8줄(훅→핵심 사실→저장할 이유→댓글 질문→팔로우 안내)로 쓰세요.")
    if len(first) > 58:
        issues.append(f"캡션 첫 줄이 {len(first)}자입니다. 55자 이내 짧은 훅 한 줄로 쓰세요.")
    if first:
        if SUMMARY_END_RE.search(first):
            issues.append("캡션 첫 줄이 뉴스 요약문('…전해졌습니다/…밝혔습니다')입니다. 실제 발언 인용 또는 반전/질문 훅으로 바꾸세요.")
        if not has_hook_signal(first):
            issues.append("캡션 첫 줄에 실제 발언 인용(\"...\")이나 물음표(?) 반전 훅이 없습니다.")
    if not any("?" in ln for ln in body_lines[1:]):
        issues.append("캡션에 의견/양자택일 댓글 질문(물음표로 끝나는 한 줄)이 없습니다.")
    if not COMMENT_ASK_RE.search(cap):
        issues.append("캡션에 댓글 질문 1개(예: '댓글로 알려주세요', '여러분은 어느 쪽?')가 없습니다.")
    tags = re.findall(r"#[^\s#]+", cap)
    if not (4 <= len(tags) <= 5):
        issues.append(f"해시태그가 {len(tags)}개입니다. 구체적 인물·프로그램·사건명으로 4~5개만 넣으세요.")

    hit = find_controversy(" ".join([cover_joined, hook, " ".join(points), cap]))
    if hit:
        issues.append(f"논란·사생활 금지어({', '.join(hit)})가 들어 있습니다. 중립·긍정 소재로 다시 쓰세요.")
    return issues


def call_gemini(candidates: list[dict]) -> tuple[dict, dict]:
    cand_summary = []
    for i, c in enumerate(candidates):
        cand_summary.append(
            f"[후보 {i} | 출처그룹={c['group']} | 사진={len(c['images'])}장]\n"
            f"- 기사 제목: {c['title']}\n"
            f"- 기사 본문:\n{c['body'][:1800]}\n"
        )

    base_prompt = f"""당신은 한국 인기 인스타그램 연예·이슈 매거진 '@star.pochak (엔터 포착)'의 수석 에디터입니다.
아래 저작권 검증을 통과한 최신 기사 후보 중 **인스타그램 릴스(비팔로워 추천·저장·공유·댓글)**에서 가장 반응이 터질 **최고 화제성 1건**을 고르고, 핵심 내용이 꽉 찬 5장 하이브리드 릴스 JSON을 작성하세요.

[1. 기사 선정 최우선 기준 — 매우 중요!]
- 연예 100%: 대중 누구나 아는 **톱스타·인기 예능·화제 드라마·시상식·실제 반전 발언/SNS 사건**을 최우선으로 고르세요.
- 생활·돈·정치·사회·사건사고(유가·금리·테슬라·정부 정책·건강 통계·해경/사고), 논란·사생활·폭로·의혹·불륜·성범죄·폭행·마약·음주운전·사기·피소·채무·이혼·학폭·고소·재판 소재는 절대 뽑지 마세요.
- 무명 신인 홍보, 단순 표창/시상식 참석 보도자료, 단순 티저/컴백 홍보성 기사는 절대 뽑지 마세요.
- 사진이 2장 이상이고 구체적인 발언(따옴표)·숫자·사건 전개가 풍부한 기사를 고르세요.

[2. 표지·카드 이미지 핵심 내용 규칙 — 추상 표현·뉴스 요약문 절대 금지!]
- cover_lines (3줄): 반드시 **① 실제 발언 인용("...") 또는 주인공 실명 + ② 기사의 핵심 반전/숫자(대괄호 [강조]) + ③ 짧은 질문/반응**을 넣으세요!
  - 좋은 예: [`"부장급 아니냐"던 유재석`, `입사 [34년차] 현실 판정에`, `"아유 아찔하네" 폭소...`]
  - 좋은 예: [`"저의 완전 비법이거든요"`, `수지 따라 [V라인 관리]하다`, `목에 피멍 든 채 나타난 김선호`]
  - 나쁜 예(절대 금지): [`가면 속 신인 밴드`, `사생활 의혹 전말`, `소속사의 단호한 입장`] ← 누가 누군지, 결론이 뭔지 빠진 맹탕 제목!
  - 나쁜 예(절대 금지): `...전해졌습니다`, `...밝혔습니다`, `...소식이 전해졌다`처럼 끝나는 뉴스 요약문!
- hook (릴스 상단 한 줄 훅, 30자 이내): 실제 발언 인용("...") 또는 반전/질문형 한 줄. 뉴스 요약문 금지.
- photo_captions (사진별 한 줄 설명, 각 18~28자): 기사 속 실제 대사·상황·결과를 콕 집어 쓰세요. ("철저한 확인에 나선 소속사" 같은 뻔한 말 금지!)
- points (4번 핵심 정리 카드 3줄, 각 14~28자·최대 30자): 기사의 **구체적 사실·숫자·인용구·최종 결과**를 3단계(발단 → 발언/반전 → 결과)로 짧고 굵게 담으세요! 한 줄 30자를 넘기지 마세요.
- ending_question (5번 엔딩 카드 질문 한 줄): 16자 이내 짧은 찬반/양자택일 질문 (예: "이 조합, 어느 쪽이세요?").

[3. 인스타그램 캡션 규칙 — 200~400자, 한 문장 한 줄 5~8줄 필수!]
- 해시태그 제외 본문 **반드시 200~400자**, **한 문장 한 줄**, 빈 줄 없이 **5~8줄**로 쓰세요. (520~750자 장문 금지!)
- 줄 구성 (줄바꿈 \\n, 각 항목 사이 빈 줄 넣지 않기):
  1) 첫 줄 훅: 실제 발언 인용("...") 또는 반전/의문문 한 문장, 50자 이내 (이모지·해시태그·인사말로 시작 금지, "…전해졌습니다 / …밝혔습니다 / …소식이 전해졌다" 요약문 절대 금지!)
  2) 핵심 사실 2~3줄: 언제·누가·무슨 일이 있었는지 + 핵심 발언/숫자 (한 줄에 한 문장씩)
  3) 저장할 이유 1줄: 예) "2026 연기대상 수상자, 이 한 장으로 정리 끝." (저장하고 싶어지는 이유만 한 줄로 — '저장해 두세요' 같은 별도 행동 요청은 넣지 않기)
  4) 댓글 질문 1줄: 찬반/양자택일 질문 하나 + "댓글로 알려주세요" (댓글 유도 1개 허용!)
  5) 팔로우 안내 1줄: "매일 가장 빠른 연예·이슈, @star.pochak 팔로우해 두세요." (가볍게 한 줄)
  6) 해시태그: 맨 아래 한 줄에 정확히 4~5개 (구체적 인물·프로그램·사건명, #좋아요 #팔로우 #뉴스 #속보 #이슈 #엔터포착 금지)
- 행동 유도(CTA)는 **댓글 질문 1개 + 팔로우(또는 저장) 1개, 총 2개까지만**.

[4. 절대 금지]
- 캡션 하단에 '출처:', '사진 출처:', '기준:' 줄 절대 금지!
- TV조선·연합뉴스·뉴시스·뉴스1·YTN 및 지드래곤(GD, 권지용) 언급/태그 절대 금지!
- 논란·사생활·폭로·불륜·성범죄·폭행·마약·음주운전·사기·피소·채무·이혼·학폭·의혹·고소·재판 단어와 소재 절대 금지!
- 상투어(귀추가 주목, 눈길을 끈다, 이목이 집중, 화제다, 관심이 쏠린다, 갑론을박, 충격, 경악, 결국, 알고 보니, 무엇보다, 뿐만 아니라, 한편, 이처럼) 사용 금지!

[후보 목록]
{chr(10).join(cand_summary)}

반드시 아래 JSON 형식으로만 응답하세요:
{{
  "candidate_index": 0,
  "tag": "2~6자 카테고리 배지 (예: 예능 화제, 스타 비하인드, 연예 이슈)",
  "cover_lines": [
    "표지 1줄 (10~15자, 실제 발언 인용 또는 실명)",
    "표지 2줄 [핵심강조구문] 포함 (10~15자)",
    "표지 3줄 (10~15자, 반전/질문/반응)"
  ],
  "hook": "릴스 상단 한 줄 훅 (실제 발언 인용 또는 반전 질문, 30자 이내)",
  "photo_captions": [
    "2번 장 사진 아래 구체적 상황·발언 한 줄 (18~28자)",
    "3번 장 사진 아래 구체적 상황·발언 한 줄 (18~28자)"
  ],
  "points_label": "4번 장 소제목 태그 (4~6자, 예: 핵심 정리, 사건 전말)",
  "points_title": "4번 장 제목 (실명·핵심 포함 16자 이내)",
  "points": [
    "1단계 발단(누가·언제·무슨 일, 14~28자·최대 30자)",
    "2단계 핵심 발언/반전(실제 인용·숫자, 14~28자·최대 30자)",
    "3단계 결과/반응(최종 결론·일정, 14~28자·최대 30자)"
  ],
  "ending_question": "5번 엔딩 카드 하단 짧은 질문 한 줄 (16자 이내, 찬반/양자택일)",
  "caption": "200~400자 완성된 인스타그램 캡션 전문 (한 문장 한 줄 5~8줄, 해시태그 4~5개 포함, 출처 줄 없음)",
  "music_hint": "추천 인스타 트렌딩 음원 무드 한 줄",
  "keywords": ["핵심키워드1", "핵심키워드2", "핵심키워드3"]
}}"""

    plan = _gemini_json(base_prompt)
    idx = int(plan.get("candidate_index", 0))
    if not (0 <= idx < len(candidates)):
        idx = 0
    chosen = candidates[idx]

    issues = validate_plan(plan, chosen)
    if issues:
        print("  [품질 게이트 보정 요청]", " / ".join(issues))
        fix_prompt = f"""이전 JSON 결과에 아래 품질 미달 항목이 있습니다. 선정된 기사 원문 사실을 바탕으로 미달 항목을 100% 보완해 완전한 JSON으로 다시 작성하세요.

[보완 필수 사항]
{chr(10).join('- ' + x for x in issues)}

[선정 기사 원문]
- 제목: {chosen['title']}
- 본문:
{chosen['body'][:2200]}

[이전 JSON]
{json.dumps(plan, ensure_ascii=False)}

[필수 준수]
- candidate_index는 {idx} 그대로 유지
- cover_lines 3줄에 실제 발언 인용("...") 또는 반전/질문 훅과 실명·숫자를 담고 2번째 줄에 [강조] 포함
- hook·캡션 첫 줄은 실제 발언 인용 또는 물음표(?) 질문으로 쓰고, "…전해졌습니다/…밝혔습니다/…소식이 전해졌다" 요약문 금지
- caption은 해시태그 제외 200~400자, 한 문장 한 줄 5~8줄: 훅 1줄 → 핵심 사실 2~3줄 → 저장할 이유 1줄 → 댓글 질문 1줄(댓글로 알려주세요) → 팔로우 안내 1줄 → 해시태그 4~5개
- points 각 14~28자(최대 30자), ending_question 16자 이내
- '출처:'/'기준:' 줄 절대 금지, 상투어·논란/사생활 금지어 금지
JSON만 출력하세요."""
        plan = _gemini_json(fix_prompt)
        plan["candidate_index"] = idx

    return plan, chosen


def frame_cover_image(src_path: Path, out_path: Path) -> None:
    """가로/세로 어떤 원본이든 얼굴·상단 구도가 제목 스크림에 가리지 않게 1080x1350으로 자연스럽게 배치."""
    im = Image.open(src_path).convert("RGB")
    w, h = im.size
    ratio = w / h
    if ratio >= 0.95:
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
        scale = max(1080 / w, 1350 / h)
        rw, rh = int(round(w * scale)), int(round(h * scale))
        res = im.resize((rw, rh), Image.LANCZOS)
        x0 = max(0, (rw - 1080) // 2)
        y0 = max(0, min(int((rh - 1350) * 0.15), rh - 1350))
        res.crop((x0, y0, x0 + 1080, y0 + 1350)).save(out_path, quality=95)


def sanitize_caption(cap: str, hook: str = "") -> str:
    """출처 줄·첫 줄 길이·과다 해시태그·팔로우 안내 누락을 자동 보정한다(한 문장 한 줄 형식 유지)."""
    lines = []
    for ln in cap.strip().splitlines():
        if re.match(r"^\s*(출처|사진\s*출처|자료\s*출처|사진제공|기준)\s*[:=]", ln):
            continue
        lines.append(ln.rstrip())
    text = "\n".join(lines).strip()
    text = re.sub(r"\n{2,}", "\n", text)
    first_line = text.split("\n")[0].strip() if text else ""
    if hook and len(first_line) > 58:
        h_line = hook.strip()
        if not h_line.endswith(("?", "!", ".")):
            h_line += "?"
        text = f"{h_line}\n{text}"
    tags = re.findall(r"#[^\s#]+", text)
    if len(tags) > 5:
        for t in tags[5:]:
            text = re.sub(rf"\s*{re.escape(t)}(?=\s|$)", "", text)
    handle = BRAND["handle"]
    if handle not in text and "팔로우" not in text:
        follow = f"매일 가장 빠른 연예·이슈, {handle} 팔로우해 두세요."
        lines = text.split("\n")
        tag_idx = next((i for i, ln in enumerate(lines) if ln.strip().startswith("#")), len(lines))
        lines.insert(tag_idx, follow)
        text = "\n".join(lines)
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


def pick_balanced_urls(items: list[dict], history: list[dict]) -> list[tuple[str, str, str]]:
    """네이트 연예 인기 랭킹 + 스포츠동아 + SBS + 조선일보를 고르게 섞어 대중 화제 후보를 우선 배치."""
    buckets: dict[str, list[tuple[str, str, str]]] = {
        "nate_ent": [],
        "sports_donga": [],
        "chosun": [],
        "sbs": [],
    }
    seen_urls: set[str] = set()
    for it in items:
        title = str(it.get("title", "")).strip()
        url = str(it.get("url") or it.get("link") or "").strip()
        if not title or not url or url in seen_urls:
            continue
        if title.startswith(("[사진]", "[포토]", "[화보]", "[MD포토]", "[OSEN사진]")):
            continue
        if has_blocked_text(title) or has_blocked_text(url) or has_high_risk(title):
            continue
        if find_controversy(title):
            continue
        if is_duplicate(title, url, history):
            continue
        seen_urls.add(url)
        if "news.nate.com" in url:
            buckets["nate_ent"].append(("네이트연예", title, url))
        elif "sports.donga.com" in url:
            buckets["sports_donga"].append(("스포츠동아", title, url))
        elif "chosun.com" in url:
            buckets["chosun"].append(("조선연예", title, url))
        elif "news.sbs.co.kr" in url:
            buckets["sbs"].append(("SBS연예", title, url))

    # 라운드로빈으로 네이트 인기 기사(대중 화제성 최고) 우선 교차 배치
    order = ["nate_ent", "sports_donga", "chosun", "sbs"]
    merged: list[tuple[str, str, str]] = []
    for round_idx in range(12):
        for k in order:
            if round_idx < len(buckets[k]):
                merged.append(buckets[k][round_idx])
    return merged


def main() -> None:
    load_dotenv_fallback()
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="텔레그램 전송 및 이력 저장 생략")
    ap.add_argument("--force", action="store_true", help="최근 90분 중복 슬롯 가드 무시")
    ap.add_argument("--max-candidates", type=int, default=10)
    a = ap.parse_args()

    today = datetime.now(KST).strftime("%Y-%m-%d")
    history = load_history()

    # 이중 트리거(수동 실행 + GitHub 크론) 중복 방지 가드: 최근 90분 내 전달 이력이 있으면 조용히 스킵 (클라우드 2슬롯 09:11·12:11 KST, 3시간 간격)
    if not a.dry_run and not a.force and history:
        try:
            last_dt = datetime.fromisoformat(str(history[-1].get("delivered_at", "")))
            if last_dt.tzinfo is None:
                last_dt = last_dt.replace(tzinfo=KST)
            mins_ago = (datetime.now(KST) - last_dt).total_seconds() / 60.0
            if 0 <= mins_ago < 90:
                print(f"[중복 슬롯 방지] {mins_ago:.1f}분 전 이미 전달 완료({history[-1].get('title', '')[:30]}) — 이번 실행 생략")
                return
        except Exception:
            pass

    feed_dir = ROOT / "data" / "feed" / today
    feed_dir.mkdir(parents=True, exist_ok=True)
    num = next_post_number(feed_dir)
    print(f"=== @star.pochak 클라우드 릴스 자동 파이프라인 v3 ({today} / n{num}) ===")

    # 1) 최신 헤드라인 수집
    run_cmd([sys.executable, str(ROOT / "scripts" / "headlines.py")])
    hl_path = feed_dir / "headlines.json"
    raw_hl = json.loads(hl_path.read_text(encoding="utf-8"))
    items = raw_hl if isinstance(raw_hl, list) else raw_hl.get("items") or raw_hl.get("headlines") or []

    # 2) 매체 균형 + 저작권·지드래곤·중복 필터링 후 안전 원문+고화질 사진 후보 확보
    candidates: list[dict] = []
    for group, title, url in pick_balanced_urls(items, history):
        try:
            body, img_urls = extract_article_and_images(url)
            if len(body) < 260 or not img_urls:
                continue
            imgs = download_valid_images(img_urls, url, feed_dir, f"cand{len(candidates)}")
            if not imgs:
                continue
            candidates.append({
                "group": group,
                "title": title,
                "url": url,
                "body": body,
                "images": imgs,
            })
            print(f"  [후보 {len(candidates)-1} | {group}] 사진 {len(imgs)}장 | {title}")
            if len(candidates) >= a.max_candidates:
                break
        except Exception as e:
            print(f"  [스킵] {title[:28]} ({e})")
            continue

    if not candidates:
        raise RuntimeError("저작권 안전 + 고화질 사진 조건을 충족하는 신규 후보 기사를 찾지 못했습니다.")

    # 3) Gemini로 대중 화제성 1위 선정 + 핵심 내용·장문 캡션 생성 (+ 품질 게이트 보정)
    plan, chosen = call_gemini(candidates)
    print(f"=== 선정 완료: [{chosen['group']}] {chosen['title']} (사진 {len(chosen['images'])}장) ===")

    # 4) 5장(또는 4장) 하이브리드 슬라이드 제작
    cover_framed = feed_dir / f"n{num}_framed.jpg"
    frame_cover_image(chosen["images"][0], cover_framed)

    cover_lines = [str(x).strip() for x in (plan.get("cover_lines") or []) if str(x).strip()][:3]
    if len(cover_lines) < 2:
        cover_lines = [chosen["title"][:13], f"[{chosen['title'][13:25]}]", "핵심 내용 정리"]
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

    photo_imgs = chosen["images"][1:3] if len(chosen["images"]) >= 2 else [chosen["images"][0]]
    photo_caps = [str(x).strip() for x in (plan.get("photo_captions") or [])]
    total_slides = 1 + len(photo_imgs) + 2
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

    end_out = feed_dir / f"n{num}_p{page_idx - 1}.jpg"
    run_cmd([
        sys.executable, str(ROOT / "scripts" / "ending_card.py"),
        "--question", str(plan.get("ending_question") or "이 소식, 어떻게 보세요?"),
        "--out", str(end_out),
    ])
    slide_paths.append(end_out)

    # 5) 9:16 릴스 변환 (여유 리듬 3.0 / 3.3 / 3.3 / 5.0 / 3.5s — 포인트 카드·엔딩 질문을 읽을 시간 확보)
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
        print(f"[DRY-RUN 완료] 릴스={reel_mp4} ({round(reel_mp4.stat().st_size / 1024 / 1024, 2)}MB), 슬라이드={len(slide_paths)}장, 캡션={len(clean_cap)}자")
        return

    # 7) 게시: 설정(reel_auto_publish)+자격증명이 모두 있으면 인스타그램 릴스로 완전 자동 게시를 시도한다.
    #    publish.mjs --reel 안전 잠금(caption_lint FAIL·금지어·하루 한도·발행 간격)을 통과한 경우에만 게시된다.
    #    자동 게시를 못 하면(설정 꺼짐·자격증명 없음·게시 실패) 지금처럼 텔레그램 수동 업로드용으로 전달한다.
    music_hint = str(plan.get("music_hint") or "트렌디한 K-POP · 밝은 예능 브금 (무음 릴스이므로 인스타 트렌딩 음원 100% 볼륨 추천)")
    auto_published = False
    posted_marker = feed_dir / f"n{num}_reel.posted.json"
    if reel_auto_publish_enabled():
        r = run_cmd([
            "node", str(ROOT / "scripts" / "publish.mjs"),
            "--dir", str(feed_dir),
            "--n", str(num),
            "--reel",
        ], check=False)
        auto_published = posted_marker.exists()
        if not auto_published:
            print(f"[자동 게시 안 됨] publish.mjs 종료코드 {r.returncode} — 텔레그램 수동 업로드용 전달로 전환합니다.")
    else:
        print("[자동 게시 꺼짐] reel_auto_publish 설정 또는 자동 게시 자격증명(IG·R2·Cloudflare)이 없어 텔레그램 전달로 진행합니다.")

    if not auto_published:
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
    print(f"=== 완료: {today} n{num} 릴스 {'인스타 자동 게시' if auto_published else '텔레그램 전달'} 및 이력 저장 성공 ===")


if __name__ == "__main__":
    main()
