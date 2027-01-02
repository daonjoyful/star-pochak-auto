"""
카드뉴스 캡션 점검 (2026-11-18 사용자: instagram-agent-skill "반영해서 카드뉴스 쪽 대폭 활용").
그 스킬의 ig-caption(caption.py)·ig-human(humanize.py) 원칙을 한국어 기사체에 맞게 옮긴 것 — 원본 스크립트는 영어 전용(한글 해시태그를 못 셈)이라 쓰지 않는다.

점검: ① 피드에서 '… 더 보기' 전에 보이는 앞부분(약 125자)을 상자로 출력 — 첫 줄이 곧 훅
      ② 첫 글자가 해시태그·이모지·인사말이면 FAIL ③ 해시태그 5개 초과 FAIL, 의미 없는 태그(#좋아요 #팔로우 #viral…) FAIL
      ④ 링크 FAIL(캡션 링크는 눌리지 않음) ⑤ '출처:' 줄 FAIL ⑥ 행동 요청은 댓글 질문 1개 + 저장/팔로우 1개, 2개까지 허용(3개 이상 WARN)
      ⑦ 2,200자 초과 FAIL, 200~400자 권장 WARN ⑧ 보이지 않는 문자(제로폭 등) — --fix 로 지움
      ⑨ 상투어(귀추가 주목·눈길을 끈다·화제다·이목이 집중…) WARN ⑩ --keywords 검색어가 본문 문장에 있는지(태그만 있으면 WARN)
      ⑪ 한 문장 한 줄 권장(한 줄 2문장 초과 WARN) ⑫ 뉴스 요약문 첫 줄('…전해졌습니다/…밝혔습니다') FAIL
      ⑬ 논란·사생활 금지어(config/brand.json topic_policy.blocklist) FAIL
Usage: python3 scripts/caption_lint.py data/feed/<날짜>/n<N>_caption.txt [--keywords "상주 지진,규모 3.6"] [--fix]
끝 줄: READY 또는 FIX (FAIL이 있으면 FIX)
"""
import argparse
import re
import sys
import unicodedata
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from brand_config import load_brand  # noqa: E402

_B = load_brand()

TRUNC = 125
TAG = re.compile(r"#[^\s#]+")
LINK = re.compile(r"https?://\S+|www\.\S+", re.I)
INVIS = re.compile(r"[​-‏⁠-⁤﻿­᠎\U000E0000-\U000E007F]")
FILLER = {"#좋아요", "#팔로우", "#맞팔", "#선팔", "#소통", "#일상", "#viral", "#fyp", "#explore", "#explorepage",
          "#instagood", "#follow", "#like4like", "#reels"}
GENERIC = {"#뉴스", "#속보", "#이슈", "#오늘의뉴스"}  # 쓸 수는 있지만 주제를 말하지 않음 → WARN
BANNED_TAGS = {f"#{_B['display_name']}", f"#{_B['brand_name']}"}
SLOP = ["귀추가 주목", "눈길을 끈다", "눈길을 끌었다", "이목이 집중", "이목을 집중", "화제다", "화제를 모으고",
        "관심이 쏠린다", "관심이 쏠리고", "갑론을박", "논란이 예상된다", "충격", "경악", "결국", "알고 보니",
        "무엇보다", "뿐만 아니라", "한편,", "이처럼", "주목할 만하다", "시사하는 바가 크다", "의미가 크다"]
RUMOR_WORDS = ["확정적이다", "충격 진실", "찌라시", "카더라", "인성 논란 확정", "폭로 터졌다", "퇴출 수순"]
AD_TRIGGERS = ["제품", "협찬", "링크", "할인", "공구", "프로모션", "제공받아", "파트너스", "수수료"]
AD_DISCLOSURE = re.compile(r"(#광고|#협찬|유료\s*광고|소정의\s*수수료|경제적\s*대가)", re.I)
SOURCE_LINE = re.compile(r"^\s*(출처|사진\s*출처|자료\s*출처|사진제공)\s*[:=]", re.M)
_GUARD = _B.get("copyright_guard", {})
BLOCKED_MEDIA = tuple(_GUARD.get("blocked_media", ["TV조선", "TV CHOSUN", "연합뉴스", "연합뉴스TV", "뉴시스", "뉴스1", "YTN"]))
HIGH_RISK_SUBJECTS = tuple(_GUARD.get("high_risk_subjects", ["지드래곤", "G-DRAGON", "GD", "권지용"]))
HIGH_RISK_PAT = re.compile(
    "|".join(rf"\b{re.escape(s)}\b" if re.fullmatch(r"[A-Za-z0-9_-]+", s) else re.escape(s) for s in HIGH_RISK_SUBJECTS),
    re.I,
)
# 논란·사생활·수사 소재 금지어(저작권 5원칙 #4) — config/brand.json topic_policy.blocklist
TOPIC_POLICY = _B.get("topic_policy", {})
CONTROVERSY_BLOCKLIST = tuple(TOPIC_POLICY.get("blocklist") or (
    "사생활", "폭로", "불륜", "성범죄", "성폭행", "폭행", "마약", "음주운전", "사기", "피소",
    "채무", "이혼", "학폭", "학교폭력", "의혹", "논란", "고소", "재판",
))
SUMMARY_END_RE = re.compile(
    r"(전해졌습니다|전해졌다|밝혔습니다|밝혔다|전했습니다|전했다|보도했습니다|보도했다"
    r"|알려졌습니다|알려졌다|소식이\s*전해\S*|습니다|입니다)[.!…]?\s*$"
)
QUOTE_CHARS = ('"', "'", "“", "”", "‘", "’", "「", "」")
ASKS = [("저장", re.compile(r"저장(해|하세요|해\s*두)")), ("팔로우", re.compile(r"팔로우")),
        ("댓글", re.compile(r"댓글(로|에|을|남겨)")), ("공유", re.compile(r"공유(해|하세요)"))]
MAX_CTAS = 2  # 댓글 질문 1개 + 저장/팔로우 1개까지 허용
GREET = re.compile(r"^(안녕|여러분|오늘은|오늘도|좋은 아침)")


def has_hook_signal(line: str) -> bool:
    """실제 발언 인용("...") 또는 물음표(?) 반전/질문 훅인지 확인한다."""
    return any(q in (line or "") for q in QUOTE_CHARS) or "?" in (line or "")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("file")
    ap.add_argument("--keywords", default="")
    ap.add_argument("--fix", action="store_true")
    a = ap.parse_args()
    text = open(a.file, encoding="utf-8").read()
    fails, warns = [], []

    inv = INVIS.findall(text) + [c for c in text if unicodedata.category(c) == "Cf" and not INVIS.match(c)]
    if inv:
        if a.fix:
            text = INVIS.sub("", text)
            text = "".join(c for c in text if unicodedata.category(c) != "Cf")
            open(a.file, "w", encoding="utf-8").write(text)
            print(f"보이지 않는 문자 {len(inv)}개 지움")
        else:
            fails.append(f"보이지 않는 문자 {len(inv)}개 (--fix 로 지움)")

    body = text.strip()
    vis = body.replace("\n", " ⏎ ")[:TRUNC]
    print("┌─ 피드에서 보이는 앞부분 (약 125자) " + "─" * 20)
    for i in range(0, len(vis), 42):
        print("│ " + vis[i:i + 42])
    print("└" + "─" * 56)

    first = body.split("\n")[0]
    if first.startswith("#") or (first and unicodedata.category(first[0]) == "So"):
        fails.append("첫 글자가 해시태그·이모지 — 첫 줄은 기사 제목(훅)")
    if GREET.match(first):
        fails.append("첫 줄이 인사말 — 첫 줄은 기사 제목(훅)")
    if len(first) > 60:
        warns.append(f"첫 줄 {len(first)}자 — 60자 안이면 피드에서 한 번에 읽힘")
    if SUMMARY_END_RE.search(first):
        fails.append("첫 줄이 뉴스 요약문('…전해졌습니다/…밝혔습니다') — 실제 발언 인용·반전·질문 훅으로")
    elif not has_hook_signal(first):
        warns.append("첫 줄에 실제 발언 인용(\"...\")·물음표(?) 없음 — 인용·반전·질문 훅 권장")
    hit_controversy = [w for w in CONTROVERSY_BLOCKLIST if w in body]
    if hit_controversy:
        fails.append(f"논란·사생활 금지어 포함({', '.join(dict.fromkeys(hit_controversy))}) — 중립·긍정 소재로 교체")

    tags = TAG.findall(body)
    _max_tags = int(_B["publishing"].get("max_hashtags", 5))
    if len(tags) > _max_tags:
        fails.append(f"해시태그 {len(tags)}개 — 최대 {_max_tags}개")
    bad = [t for t in tags if t in BANNED_TAGS]
    if bad:
        fails.append(f"쓰지 않는 태그: {' '.join(bad)}")
    filler = [t for t in tags if t.lower() in FILLER]
    if filler:
        fails.append(f"의미 없는 태그: {' '.join(filler)} — 주제를 말하는 태그로")
    gen = [t for t in tags if t in GENERIC]
    if gen:
        warns.append(f"넓은 태그: {' '.join(gen)} — 5칸 중 하나는 구체 주제 태그가 낫다")
    if LINK.search(body):
        fails.append("링크 — 캡션 링크는 눌리지 않음")
    if SOURCE_LINE.search(body):
        fails.append("캡션 하단 출처 표기 제외 정책 위반 — '출처:' 줄을 제거하세요")
    rumors = [w for w in RUMOR_WORDS if w in body]
    if rumors:
        warns.append(f"루머·단정 표현 주의: {', '.join(rumors)} — 2개 이상 매체 교차 확인 및 중립 서술 필요")
    if any(k in body for k in AD_TRIGGERS) and not AD_DISCLOSURE.search(body):
        warns.append("제품·제휴·링크 언급 감지 — 경제적 대가가 있다면 '#광고/#협찬/유료 광고 포함' 명시 필수")
    hit_media = [m for m in BLOCKED_MEDIA if m.lower() in body.lower()]
    if hit_media:
        fails.append(f"저작권 주의 매체사 포함({', '.join(dict.fromkeys(hit_media))}) — TV조선·연합뉴스·뉴시스·뉴스1·YTN 기사·사진·출처 인용 금지(타 매체 자료로 대체)")
    hit_first = HIGH_RISK_PAT.findall(first)
    hit_tags = [t for t in tags if HIGH_RISK_PAT.search(t)]
    hit_body = HIGH_RISK_PAT.findall(body)
    if hit_first or hit_tags:
        fails.append(f"저작권 고위험 인물 단독 주제/태그 감지({', '.join(dict.fromkeys(hit_first + hit_tags))}) — 지드래곤 사진·영상·단독 주제·해시태그 사용 금지")
    elif hit_body:
        warns.append(f"고위험 인물 본문 언급({', '.join(dict.fromkeys(hit_body))}) — 사진·영상·단독 주제가 아닌 보조 텍스트 언급인지 확인")
    asks = [n for n, r in ASKS if r.search(body)]
    if len(asks) > MAX_CTAS:
        warns.append(f"행동 요청 {len(asks)}개({', '.join(asks)}) — 댓글 질문 1개 + 저장/팔로우 1개, {MAX_CTAS}개까지만")
    if "팔로우" not in asks and _B["handle"] not in text:
        fails.append("팔로우 한 줄 없음 — 해시태그 위에 이 소식에 맞춘 팔로우 이유 한 줄(SKILL 7-1, 2026-11-22)")
    body_no_tags = re.sub(r"\s+", " ", TAG.sub("", body)).strip()
    if len(body_no_tags) > 2200:
        fails.append(f"{len(body_no_tags)}자 — 최대 2,200자")
    elif not (200 <= len(body_no_tags) <= 400):
        warns.append(f"본문 {len(body_no_tags)}자 — 200~400자 권장(한 문장 한 줄 5~8줄)")
    hits = [w for w in SLOP if w in body]
    if hits:
        warns.append(f"상투어: {', '.join(hits)} — 사실 문장으로")
    if "—" in body and body.count("—") > 2:
        warns.append(f"긴 줄표(—) {body.count('—')}개 — 쉼표·마침표로")
    prose = TAG.sub("", body)
    for k in [k.strip() for k in a.keywords.split(",") if k.strip()]:
        if k.replace(" ", "") not in prose.replace(" ", ""):
            warns.append(f"검색어 '{k}'가 본문 문장에 없음 — 인스타 검색은 본문 글을 읽는다")
    for ln in [x.strip() for x in body.split("\n") if x.strip() and not x.strip().startswith("#")]:
        n = len(re.findall(r"[.!?]\s|다\.$|[.!?]$", ln))
        if n > 2:
            warns.append(f"한 줄에 {n}문장 — 한 문장 한 줄로 나눠서")
            break

    for f in fails:
        print("FAIL", f)
    for w in warns:
        print("WARN", w)
    print("FIX" if fails else "READY")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
