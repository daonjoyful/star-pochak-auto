"""
인스타그램 게시물 성과 요약 리포트 생성기.
insights.json(insights.mjs 수집 결과)을 분야·형식·시간대별로 집계해 insights_summary.md를 생성한다.

Usage: python3 scripts/insights_report.py [--days 14] [--telegram]
"""
from __future__ import annotations

import argparse
import collections
import json
import re
import statistics as st
import sys
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from brand_config import data_root, load_brand, load_env  # noqa: E402

BRAND = load_brand()
BASE = data_root()
SRC = BASE / "insights.json"
OUT = BASE / "insights_summary.md"

FIELDS = [
    ("연예·예능", r"솔로|계약결혼|예능|방송|배우|가수|아이돌|열애|이혼|드라마|연예|컴백|그래미|소속사"),
    ("스포츠", r"축구|야구|농구|배구|골프|올림픽|월드컵|대표팀|감독|선수|경기"),
    ("부동산", r"아파트|재건축|집값|전세|월세|부동산|분양|청약|재초환|매물|강남"),
    ("증시·코인", r"코스피|코스닥|증시|주가|비트코인|코인|상장|IPO|엔비디아|반도체|주주"),
    ("생활·돈", r"할인|지원금|환급|세금|요금|보험|연금|대출|금리|카드|쿠폰|항공권|수능|재난|지진|날씨"),
    ("사건·사회", r"경찰|검찰|압수수색|사고|화재|실종|해킹|유출|재판|선고|무죄|구속"),
    ("정치", r"대통령|국회|민주당|국민의힘|특검|장관|여당|야당|선관위|탄핵|지지율|예산"),
]


def field(title: str) -> str:
    for name, pat in FIELDS:
        if re.search(pat, title):
            return name
    return "기타"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=14)
    ap.add_argument("--telegram", action="store_true")
    a = ap.parse_args()

    if not SRC.exists():
        print(f"성과 파일이 없습니다: {SRC} (먼저 node scripts/insights.mjs 실행)")
        sys.exit(1)

    posts = [p for p in json.loads(SRC.read_text(encoding="utf-8"))["posts"].values() if p.get("views") is not None]
    recent = [p for p in posts if p["age_h"] <= a.days * 24]
    ripe = [p for p in recent if p["age_h"] >= 24]
    med = lambda xs: st.median(xs) if xs else 0

    lines = [f"# {BRAND['display_name']} 성과 요약 (최근 {a.days}일, 게시 24시간 경과 {len(ripe)}개 기준)", ""]
    lines.append(
        f"- 조회수 중앙값 {med([p['views'] for p in ripe]):.0f} · 도달 중앙값 {med([p['reach'] or 0 for p in ripe]):.0f}"
        f" · 저장 합 {sum(p.get('saved') or 0 for p in ripe)} · 공유 합 {sum(p.get('shares') or 0 for p in ripe)}"
        f" · 팔로우 유입 합 {sum(p.get('follows') or 0 for p in ripe)}"
    )

    hour_key = lambda p: p.get("local_hour", p.get("kst_hour", 0))
    date_key = lambda p: p.get("local_date", p.get("kst_date", ""))

    for title, key in (
        ("분야", lambda p: field(p["title"])),
        ("형식", lambda p: p["type"]),
        ("시간대", lambda p: f"{hour_key(p) // 3 * 3:02d}~{hour_key(p) // 3 * 3 + 2:02d}시"),
    ):
        g = collections.defaultdict(list)
        for p in ripe:
            g[key(p)].append(p["views"])
        lines += ["", f"## {title}별 조회수 중앙값"]
        for k, v in sorted(g.items(), key=lambda kv: -med(kv[1])):
            lines.append(f"- {k}: {med(v):.0f} ({len(v)}개)")

    by_day = collections.defaultdict(list)
    for p in ripe:
        by_day[date_key(p)].append(p["views"])
    lines += ["", "## 하루 게시 수 vs 건당 조회수"]
    for d, v in sorted(by_day.items())[-10:]:
        lines.append(f"- {d}: {len(v)}건, 건당 중앙 {med(v):.0f}")

    lines += ["", "## 상위 성과 TOP 5"]
    for p in sorted(ripe, key=lambda p: -p["views"])[:5]:
        lines.append(f"- {p['views']} · {field(p['title'])} · {p['type']} · {date_key(p)} {hour_key(p):02d}시 · {p['title'][:60]}")

    lines += ["", "## 하위 성과 5"]
    for p in sorted(ripe, key=lambda p: p["views"])[:5]:
        lines.append(f"- {p['views']} · {field(p['title'])} · {p['type']} · {date_key(p)} {hour_key(p):02d}시 · {p['title'][:60]}")

    fresh = [p for p in recent if p["age_h"] < 24]
    if fresh:
        lines += ["", "## 24시간 미만 게시물 (참고)"]
        for p in sorted(fresh, key=lambda p: -p["views"]):
            lines.append(f"- {p['views']} ({p['age_h']}시간) · {p['title'][:60]}")

    text = "\n".join(lines) + "\n"
    OUT.write_text(text, encoding="utf-8")
    print(text)

    if a.telegram:
        env = load_env()
        token = env.get("TELEGRAM_BOT_TOKEN", "").strip()
        chat_id = env.get("TELEGRAM_CHAT_ID", "").strip()
        if not token or not chat_id:
            print("텔레그램 환경변수(TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID)가 없어 전송을 생략합니다.")
            return
        msg = "📊 " + "\n".join(lines[:40])[:3900]
        req = urllib.request.Request(
            f"https://api.telegram.org/bot{token}/sendMessage",
            data=json.dumps({"chat_id": chat_id, "text": msg}).encode(),
            headers={"Content-Type": "application/json"},
        )
        urllib.request.urlopen(req, timeout=20)


if __name__ == "__main__":
    main()
