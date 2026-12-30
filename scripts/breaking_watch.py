"""
카드뉴스 자동화 속보 감시 (2026-11-17 사용자 "하루 발행 갯수 정하지 말고 … 속보 / 특보가 있다면 올리는게 어떨까").
네이버 뉴스 속보 목록(정치·정책·경제·사회·생활·IT·세계)과 연예·스포츠 RSS(연합뉴스·뉴시스·SBS)에서 제목이 [속보]·[특보]·[1보]로 시작하는 기사를 모아,
처음 보는 것만 data/feed/breaking_seen.json 에 기록하고 출력한다. LLM 없이 도는 가벼운 스크립트 —
새 속보가 없으면 "새 속보 없음" 한 줄로 끝나므로, 예약 작업은 이 결과가 비었을 때 바로 종료한다.

같은 사건을 여러 매체가 [속보]로 내면 한 묶음으로 센다(제목 핵심어 겹침). outlets = 그 묶음의 매체 수.
게시 판단(2개 매체 이상 확인·정치 균형·선정성 제외)은 작업자가 한다.

Usage: python3 scripts/breaking_watch.py [--json] [--dry]
"""
import argparse
import datetime
import html
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from brand_config import data_root  # noqa: E402
from headlines import get, is_blocked  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SEEN = data_root() / "breaking_seen.json"
# 지난 24시간 [속보] 제목·매체 기록 — 같은 사건이 제목을 바꿔 계속 나오면 누적으로 센다
# (2026-11-19 사용자 "속보가 좀 늦는 것 같아" — 리트 만점자 건이 아침부터 매체 수십 곳에 나왔는데
#  10분 단위로는 매번 새 제목 1곳씩만 잡혀 '매체 1곳'으로 걸러졌다)
LOG = data_root() / "breaking_log.json"
N = "https://news.naver.com/breakingnews/section/"
LISTS = [
    ("정치", N + "100/269"), ("정치", N + "100/264"), ("정치", N + "100/265"),
    # 2026-11-17 사용자 "정치 뿐만 아니라 연예 이슈, 스포츠, 아이티, 정책, 생활 등 다양한 속보 특보"
    ("정책", N + "100/266"), ("외교·안보", N + "100/267"), ("북한", N + "100/268"),
    ("경제", N + "101/263"), ("부동산", N + "101/260"), ("증권", N + "101/258"), ("금융", N + "101/259"),
    ("산업", N + "101/261"), ("생활경제", N + "101/310"),
    ("사회", N + "102/249"), ("교육", N + "102/250"), ("노동", N + "102/251"), ("식품·의료", N + "102/255"),
    ("사회", N + "102/257"),
    ("생활", N + "103/245"), ("건강", N + "103/241"), ("교통", N + "103/240"), ("날씨", N + "103/248"),
    ("IT", N + "105/230"), ("IT", N + "105/731"), ("IT", N + "105/226"), ("IT", N + "105/732"), ("과학", N + "105/228"),
    ("세계", N + "104/322"), ("세계", N + "104/232"),
]
# 연예·스포츠 RSS (저작권 주의 매체사 TV조선·연합뉴스·뉴시스·뉴스1·YTN 제외)
RSS = [
    ("연예", "https://news.sbs.co.kr/news/SectionRssFeed.do?sectionId=14", "SBS"),
    ("스포츠", "https://news.sbs.co.kr/news/SectionRssFeed.do?sectionId=09", "SBS"),
]
FLASH = re.compile(r"^\s*[\[［(](속보|특보|1보|긴급)[\]］)]")
STOP = {"속보", "특보", "1보", "긴급", "종합", "단독", "오늘", "정부", "대통령"}


def items(page):
    # <a href="기사" class="sa_text_title"><strong class="sa_text_strong">제목</strong> … <div class="sa_text_press">매체</div>
    for m in re.finditer(r'href="(https://n\.news\.naver\.com/[^"]+)"[^>]*class="sa_text_title[^"]*"[^>]*>\s*'
                         r'<strong class="sa_text_strong">([^<]+)</strong>[\s\S]{0,1500}?class="sa_text_press"[^>]*>([^<]+)<', page):
        yield html.unescape(m.group(2)).strip(), m.group(1), html.unescape(m.group(3)).strip()


def rss_items(page, max_age_min=90):
    from email.utils import parsedate_to_datetime
    now = datetime.datetime.now(datetime.timezone.utc)
    for it in re.findall(r"<item>([\s\S]*?)</item>", page):
        t = re.search(r"<title>(?:<!\[CDATA\[)?([\s\S]*?)(?:\]\]>)?</title>", it)
        l = re.search(r"<link>(?:<!\[CDATA\[)?\s*([^<\]\s]+)", it)
        d = re.search(r"<pubDate>([^<]+)</pubDate>", it)
        if not (t and l):
            continue
        try:
            if d and (now - parsedate_to_datetime(d.group(1).strip())).total_seconds() > max_age_min * 60:
                continue
        except Exception:
            pass
        yield html.unescape(t.group(1)).strip(), l.group(1).strip()


def words(title):
    t = FLASH.sub("", title)
    return {w for w in re.findall(r"[가-힣A-Za-z0-9]{2,}", t) if w not in STOP}


MAJOR = ("연합뉴스", "뉴시스", "뉴스1", "KBS", "MBC", "SBS", "YTN", "JTBC", "MBN", "채널A", "TV조선", "연합뉴스TV")


def covered_text():
    # 최근 36시간 안에 만든 카드뉴스·릴스의 훅·캡션 앞부분 — 이미 다룬 사건은 밀린 속보에서 뺀다
    base = data_root()
    out = []
    for k in (0, 1):
        d = base / (datetime.datetime.now() - datetime.timedelta(days=k)).strftime("%Y-%m-%d")
        if not d.exists():
            continue
        for f in list(d.glob("n*_caption.txt")) + list(d.glob("n*_hook.txt")):
            out.append(f.read_text(encoding="utf-8", errors="ignore")[:400])
    t = "\n".join(out)
    return t + "\n" + re.sub(r"\s+", "", t)  # '교육부 장관'도 '교육부장관'으로 맞게


def backlog(hours, top):
    """밀린 속보 (2026-11-22 사용자 "카드뉴스 발행량 적어").
    간격 규칙 때문에 그 10분에 못 만든 속보는 seen에 올라가 다시 안 나왔다 — 오늘 11~12시 속보 101건 중 게시 2건,
    오후엔 '새 속보 없음'만 반복. 지난 N시간 기록을 사건별로 묶어, 아직 안 다룬 것 중 큰 순서로 보여준다."""
    log = json.loads(LOG.read_text()) if LOG.exists() else []
    cut = (datetime.datetime.now() - datetime.timedelta(hours=hours)).isoformat()
    recent = [x for x in log if x["at"] >= cut]
    # 묶음 단어를 계속 불리면(|=) 교육장관·AI커닝·시험이 한 덩어리가 된다 — 첫 제목 단어(seed)와만 비교
    groups = []
    for x in sorted(recent, key=lambda x: x["at"], reverse=True):
        w = set(x["words"])
        for g in groups:
            if len(w & g["seed"]) >= 2:
                g["items"].append(x)
                break
        else:
            groups.append({"seed": w, "items": [x]})
    done = covered_text()
    rows = []
    for g in groups:
        # 이미 다룬 사건: 묶음 안 제목 하나라도 핵심어 절반 이상이 최근 훅·캡션에 있으면
        if any(x["words"] and sum(w in done for w in x["words"]) / len(x["words"]) >= 0.4 for x in g["items"]):
            continue
        hit24 = [x for x in log if len(g["seed"] & set(x["words"])) >= 2]
        press = sorted({x["press"] for x in hit24 if x["press"]})
        major = [p for p in press if p.startswith(MAJOR)]
        if len(press) < 2 and not major:
            continue
        last = max(x["at"] for x in g["items"])
        rows.append({"title": g["items"][0]["title"], "url": g["items"][0]["url"], "outlets_24h": len(press),
                     "flashes_24h": len(hit24), "major": major[:3], "last_at": last})
    rows.sort(key=lambda r: (r["outlets_24h"], r["flashes_24h"], r["last_at"]), reverse=True)
    if not rows:
        print("밀린 속보 없음")
        return
    for r in rows[:top]:
        yna = "📌연합 " if any(p.startswith("연합뉴스") for p in r["major"]) else ""
        print(f"{yna}{r['title']} — 24시간 누적 매체 {r['outlets_24h']}곳·속보 {r['flashes_24h']}건"
              f" (주요 {', '.join(r['major']) or '없음'}, 마지막 {r['last_at'][11:16]}) {r['url']}")


# 연예·스포츠 화제 (2026-11-22 사용자 "주제도 정치 사회 외에도 연예, 스포츠도 많이 올리고")
# 연예·스포츠는 [속보] 제목이 거의 안 붙어 속보 감시에 안 잡힌다 — 제목 상관없이 최근 기사를 모아
# 여러 매체가 같이 쓴 화제(핵심어 2개 이상 겹침) 순으로 보여준다.
SOFT_RSS = [r for r in RSS if r[0] in ("연예", "스포츠")] + [
    ("연예", "https://rss.donga.com/sportsdonga/entertainment.xml", "스포츠동아"),
    ("스포츠", "https://rss.donga.com/sportsdonga/sports.xml", "스포츠동아"),
    ("연예", "https://www.chosun.com/arc/outboundfeeds/rss/category/entertainments/?outputType=xml", "조선일보"),
    ("스포츠", "https://www.chosun.com/arc/outboundfeeds/rss/category/sports/?outputType=xml", "조선일보"),
]
SOFT_SKIP = re.compile(r"\[(사진|포토|화보|하이라이트|오늘의|운세|날씨|편성)|^\[?(포토|사진)\]?|하이라이트\]")


def soft(hours, top):
    from email.utils import parsedate_to_datetime
    now = datetime.datetime.now(datetime.timezone.utc)
    arts = []
    for section, url, press in SOFT_RSS:
        try:
            page = get(url)
        except Exception as e:
            print(f"⚠️ {section}·{press}: {e}", file=sys.stderr)
            continue
        for it in re.findall(r"<item>([\s\S]*?)</item>", page):
            t = re.search(r"<title>(?:<!\[CDATA\[)?([\s\S]*?)(?:\]\]>)?</title>", it)
            l = re.search(r"<link>(?:<!\[CDATA\[)?\s*([^<\]\s]+)", it)
            d = re.search(r"<pubDate>([^<]+)</pubDate>", it)
            if not (t and l and d):
                continue  # 날짜 없는 피드는 옛 기사가 섞인다
            try:
                age = (now - parsedate_to_datetime(d.group(1).strip())).total_seconds()
            except Exception:
                continue
            title = html.unescape(t.group(1)).strip()
            link = l.group(1).strip()
            if age > hours * 3600 or SOFT_SKIP.search(title) or is_blocked(title, link, press):
                continue
            arts.append({"section": section, "title": title, "url": link, "press": press, "words": words(title)})
    groups = []
    for a in arts:
        for g in groups:
            if len(a["words"] & g["seed"]) >= 2:
                g["items"].append(a)
                break
        else:
            groups.append({"seed": a["words"], "items": [a]})
    done = covered_text()
    rows = []
    for g in groups:
        if any(x["words"] and sum(w in done for w in x["words"]) / len(x["words"]) >= 0.4 for x in g["items"]):
            continue
        press = sorted({x["press"] for x in g["items"]})
        rows.append({"section": g["items"][0]["section"], "title": g["items"][0]["title"], "url": g["items"][0]["url"],
                     "press": press, "n": len(g["items"])})
    rows.sort(key=lambda r: (len(r["press"]), r["n"]), reverse=True)
    if not rows:
        print("연예·스포츠 화제 없음")
        return
    for r in rows[:top]:
        print(f"[{r['section']}] {r['title']} — 매체 {len(r['press'])}곳({', '.join(r['press'][:4])})·기사 {r['n']}건 {r['url']}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--dry", action="store_true", help="기록(breaking_seen.json)을 바꾸지 않고 보기만")
    ap.add_argument("--backlog", type=float, metavar="HOURS", help="지난 N시간 속보 중 아직 안 다룬 것(큰 순)")
    ap.add_argument("--soft", type=float, metavar="HOURS", help="지난 N시간 연예·스포츠 화제(제목 [속보] 아니어도)")
    ap.add_argument("--top", type=int, default=5)
    a = ap.parse_args()
    if a.soft:
        soft(a.soft, a.top)
        return
    if a.backlog:
        backlog(a.backlog, a.top)
        return
    seen = json.loads(SEEN.read_text()) if SEEN.exists() else {}
    flashes = []
    for section, url in LISTS:
        try:
            page = get(url)
        except Exception as e:  # 한 곳이 막혀도 나머지는 본다
            print(f"⚠️ {section}: {e}", file=sys.stderr)
            continue
        for title, href, press in items(page):
            if FLASH.match(title) and not is_blocked(title, href, press):
                flashes.append({"section": section, "title": title, "url": href, "press": press})
    for section, url, press in RSS:
        try:
            page = get(url)
        except Exception as e:
            print(f"⚠️ {section}·{press}: {e}", file=sys.stderr)
            continue
        for title, href in rss_items(page):
            if FLASH.match(title) and not is_blocked(title, href, press):
                flashes.append({"section": section, "title": title, "url": href, "press": press})

    # 같은 사건 묶기: 핵심어 2개 이상 겹치면 같은 묶음
    groups = []
    for f in flashes:
        w = words(f["title"])
        for g in groups:
            if len(w & g["words"]) >= 2:
                g["items"].append(f)
                g["words"] |= w
                break
        else:
            groups.append({"words": w, "items": [f]})

    now = datetime.datetime.now().isoformat(timespec="seconds")
    log = json.loads(LOG.read_text()) if LOG.exists() else []
    cut24 = (datetime.datetime.now() - datetime.timedelta(hours=24)).isoformat()
    log = [x for x in log if x["at"] >= cut24]
    logged = {x["url"] for x in log}
    for f in flashes:
        if f["url"] not in logged:
            log.append({"at": now, "url": f["url"], "press": f["press"], "title": f["title"], "words": sorted(words(f["title"]))})
            logged.add(f["url"])

    def story(gw):
        # 24시간 안 같은 사건: 핵심어 2개 이상 겹치는 [속보] — 매체 수, 속보 건수, 첫 속보 시각
        hit = [x for x in log if len(gw & set(x["words"])) >= 2]
        return {"outlets_24h": len({x["press"] for x in hit if x["press"]}), "flashes_24h": len(hit),
                "first_at": min((x["at"] for x in hit), default=now)}

    new = []
    for g in groups:
        key = " ".join(sorted(g["words"]))[:120]
        urls = {i["url"] for i in g["items"]}
        if any(u in seen for u in urls) or key in seen:
            for u in urls:
                seen.setdefault(u, now)
            continue
        for u in urls:
            seen[u] = now
        seen[key] = now
        new.append({
            "title": g["items"][0]["title"],
            "section": g["items"][0]["section"],
            "outlets": sorted({i["press"] for i in g["items"]}),
            "urls": sorted(urls)[:5],
            **story(g["words"]),
        })

    # 3일 지난 기록은 지운다
    cut = (datetime.datetime.now() - datetime.timedelta(days=3)).isoformat()
    seen = {k: v for k, v in seen.items() if v >= cut}
    SEEN.parent.mkdir(parents=True, exist_ok=True)
    if not a.dry:
        SEEN.write_text(json.dumps(seen, ensure_ascii=False, indent=1))
        LOG.write_text(json.dumps(log, ensure_ascii=False))

    if a.json:
        print(json.dumps(new, ensure_ascii=False, indent=2))
    elif not new:
        print("새 속보 없음")
    else:
        for n in new:
            big = " 🔥진행 중 큰 사건" if n["outlets_24h"] >= 6 or n["flashes_24h"] >= 5 else ""
            yna = "📌연합 " if any(o.startswith("연합뉴스") for o in n["outlets"]) else ""
            print(f"{yna}[{n['section']}] {n['title']} — 매체 {len(n['outlets'])}곳({', '.join(n['outlets'][:4])})"
                  f" · 24시간 누적 매체 {n['outlets_24h']}곳·속보 {n['flashes_24h']}건(첫 속보 {n['first_at'][11:16]}){big}")


if __name__ == "__main__":
    main()
