"""
카드뉴스 스토리 한 장 (9:16, 1080x1920) — 피드 카드(4:5, 1080x1350)를 가운데 두고 위·아래 검정 띠에 안내 글자.
2026-11-18 사용자 "정리 카드 스토리 여러 장을 올리는 것으로, 1~4시간 마다 아니면 너가 판단해봐".
인스타 스토리는 위 250px(프로필 줄)·아래 320px(답장창)가 가려지므로 카드를 92%로 줄여 그 사이(y 250~1600)에 넣는다
(instagram-agent-skill ig-story "nothing above y=250 or below y=1600"). 흐림 배경은 쓰지 않는다.
첫 장에는 '왜 봐야 하는지' 한 줄(--hook)을 카드 위에 둔다 — 설명 없이 피드 글을 그대로 올린 스토리는 넘겨진다(ig-story).

Usage: python3 scripts/story_frame.py <카드.jpg> <출력.jpg> --page "1/4"
"""
import argparse
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).parent))
from brand_config import load_brand  # noqa: E402
from card_style import BOLD  # noqa: E402

_B = load_brand()
from news_card import TEMPLATES, tinted  # noqa: E402

W, H = 1080, 1920
ap = argparse.ArgumentParser()
ap.add_argument("card")
ap.add_argument("out")
ap.add_argument("--page", default="")
ap.add_argument("--hook", default="")
ap.add_argument("--cta", default=f"{_B['story_cta']}  ·  {_B['handle']}")  # 릴스(news_reel.py)는 다른 문구
a = ap.parse_args()

tpl = TEMPLATES["default"]
canvas = Image.new("RGBA", (W, H), (0, 0, 0, 255))
card = Image.open(a.card).convert("RGBA")
cw = int(W * 0.92)
card = card.resize((cw, round(card.height * cw / card.width)), Image.LANCZOS)
top = 300
canvas.alpha_composite(card, ((W - cw) // 2, top))
if a.page:
    p = tinted(a.page, 32, (235, 235, 235, 255), font=BOLD, squeeze=1)
    canvas.alpha_composite(p, (W - (W - cw) // 2 - p.width, top - p.height - 22))
if a.hook:
    h = tinted(a.hook, 40, (255, 255, 255, 255), squeeze=1)
    if h.width > cw - 160:
        h = tinted(a.hook, int(40 * (cw - 160) / h.width), (255, 255, 255, 255), squeeze=1)
    canvas.alpha_composite(h, ((W - cw) // 2, top - h.height - 22))
cta = tinted(a.cta, 38, tpl["accent"], font=BOLD, squeeze=1)
canvas.alpha_composite(cta, ((W - cta.width) // 2, top + card.height + 34))
canvas.convert("RGB").save(a.out, quality=93)
print(a.out)
