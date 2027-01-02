"""
@star.pochak 릴스용 연예 헤드라인 수집 (연예 전용 100%).
SBS 연예 · 스포츠동아 연예 · 조선 연예 RSS와 네이트 연예 랭킹의 제목·링크를 모아
data/feed/<날짜>/headlines.json 에 저장한다.
생활·문화(103)·사회(102)·네이트 사회 등 연예 밖 수집원은 제외했고,
주의 매체사 5곳·고위험 인물(지드래곤)과 함께 논란·사생활 키워드(config/brand.json topic_policy.blocklist)도 거른다.

Usage: python3 scripts/headlines.py [--date 2026-10-26]
"""
import argparse
import datetime
import html
import json
import re
import urllib.request
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).parent))
from brand_config import data_root, load_brand  # noqa: E402

_B = load_brand()
_GUARD = _B.get("copyright_guard", {})
BLOCKED_MEDIA = tuple(_GUARD.get("blocked_media", ["TV조선", "TV CHOSUN", "연합뉴스", "연합뉴스TV", "뉴시스", "뉴스1", "YTN"]))
BLOCKED_DOMAINS = tuple(_GUARD.get("blocked_domains", ["yna.co.kr", "yonhapnews.co.kr", "newsis.com", "news1.kr", "ytn.co.kr", "tvchosun.com"]))
HIGH_RISK_SUBJECTS = tuple(_GUARD.get("high_risk_subjects", ["지드래곤", "G-DRAGON", "GD", "권지용"]))
HIGH_RISK_PAT = re.compile(
    "|".join(rf"\b{re.escape(s)}\b" if re.fullmatch(r"[A-Za-z0-9_-]+", s) else re.escape(s) for s in HIGH_RISK_SUBJECTS),
    re.I,
)

ROOT = Path(__file__).resolve().parent.parent
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130 Safari/537.36"
# 연예 전용 수집원(생활·문화·사회 수집원 제거) — 저작권 주의 매체사(TV조선·연합뉴스·뉴시스·뉴스1·YTN) 제외
SOURCES = [
    ("RSS", "연예·SBS", "https://news.sbs.co.kr/news/SectionRssFeed.do?sectionId=14"),
    ("RSS", "연예·스포츠동아", "https://rss.donga.com/sportsdonga/entertainment.xml"),
    ("RSS", "연예·조선", "https://www.chosun.com/arc/outboundfeeds/rss/category/entertainments/?outputType=xml"),
    ("네이트", "연예", "https://news.nate.com/rank/interest?sc=ent"),
]

# 논란·사생활·수사 소재 차단어(저작권 5원칙 #4) — 중립·긍정(열애·결혼·컴백·캐스팅·수상·흥행·공식 발표)은 통과
TOPIC_POLICY = _B.get("topic_policy", {})
CONTROVERSY_BLOCKLIST = tuple(TOPIC_POLICY.get("blocklist") or (
    "사생활", "폭로", "불륜", "성범죄", "성폭행", "폭행", "마약", "음주운전", "사기", "피소",
    "채무", "이혼", "학폭", "학교폭력", "의혹", "논란", "고소", "재판",
))


def has_controversy(text: str) -> bool:
    t = text or ""
    return any(w in t for w in CONTROVERSY_BLOCKLIST)


def is_blocked_media(url: str, press: str = "") -> bool:
    low_url = (url or "").lower()
    if any(d in low_url for d in BLOCKED_DOMAINS):
        return True
    if press and any(m.lower() in press.lower() for m in BLOCKED_MEDIA):
        return True
    return False


def is_blocked(title: str, url: str, press: str = "") -> bool:
    # 주의 매체사 5곳 소스 차단 (동일 주제의 타 매체 기사는 유지)
    if is_blocked_media(url, press):
        return True
    # 고위험 인물(지드래곤 등)은 단독(주어) 주제만 수집에서 제외하고, 타 배우 기사의 보조 언급은 허용
    t = (title or "").strip()
    if re.match(r"^(?:\[[^\]]+\]\s*)?(?:" + HIGH_RISK_PAT.pattern + r")", t, re.I):
        return True
    # 논란·사생활·수사 소재는 수집 단계에서 제외
    if has_controversy(t):
        return True
    return False


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    raw = urllib.request.urlopen(req, timeout=20).read()
    for enc in ("utf-8", "euc-kr"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "ignore")


def parse(site, page):
    items = []
    if site == "RSS":
        for it in re.findall(r"<item>([\s\S]*?)</item>", page):
            t = re.search(r"<title>(?:<!\[CDATA\[)?([\s\S]*?)(?:\]\]>)?</title>", it)
            l = re.search(r"<link>(?:<!\[CDATA\[)?\s*([^<\]\s]+)", it)
            if t and l:
                items.append((t.group(1), l.group(1).strip(), ""))
    elif site == "네이버":
        # <a href="기사" class="sa_text_title ..."><strong class="sa_text_strong">제목</strong> ... class="sa_text_press">매체<
        for href, title, press in re.findall(
            r'href="(https://n\.news\.naver\.com/[^"]+)"[^>]*class="sa_text_title[^"]*"[^>]*>\s*'
            r'<strong class="sa_text_strong">([^<]+)</strong>[\s\S]{0,1500}?class="sa_text_press"[^>]*>([^<]+)<',
            page,
        ):
            items.append((title, href, html.unescape(press).strip()))
    else:
        for href, title in re.findall(r'<a href="(//news\.nate\.com/view/[^"]+)"[^>]*>[\s\S]{0,400}?<h\d[^>]*>([^<]+)</h\d>', page):
            items.append((title, "https:" + href.split("?")[0], ""))
    seen, out = set(), []
    for title, href, press in items:
        title = html.unescape(title).strip()
        if not title or title in seen or is_blocked(title, href, press):
            continue
        seen.add(title)
        row = {"title": title, "url": href}
        if press:
            row["press"] = press
        out.append(row)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=datetime.date.today().isoformat())
    a = ap.parse_args()
    result = []
    for site, section, url in SOURCES:
        try:
            got = parse(site, get(url))[:15]
        except Exception as e:  # 한 곳이 막혀도 나머지는 모은다
            print(f"⚠️ {site} {section}: {e}")
            got = []
        for rank, it in enumerate(got, 1):
            result.append({"site": site, "section": section, "rank": rank, **it})
        print(f"{site} {section}: {len(got)}건")
    out = data_root() / a.date / "headlines.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2))
    print(f"→ {out.relative_to(ROOT)} ({len(result)}건)")


if __name__ == "__main__":
    main()
