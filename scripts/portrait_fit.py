"""
인물 사진을 news_card 위쪽 영역(1080x810)에 꽉 채워 자른다 (2026-10-29 사용자: "초상권 문제없는 선에서 실제 인물").
2026-10-30 사용자: "사진출처 남기지 말고, 페이드인 효과 주지마" → 출처 글자·가장자리 흐림 없이 사진을 그대로 꽉 채운다.
머리 꼭대기(top)~턱(bottom)이 영역 위 65% 안에 들어가게 4:3 창을 잡는다(제목 줄에 얼굴이 가리지 않게).

Usage: python3 scripts/portrait_fit.py <원본> <출력.jpg> <머리꼭대기y> <턱y> [얼굴중심x] [--still]
  → news_card.py --media <출력.jpg>
  --still: 1장 정지 이미지용 1080x1350(4:5 전체). 머리~턱이 위 8%~55% 안(아래 40%는 제목 자리), 2026-11-17.
"""
import sys

from PIL import Image

STILL = "--still" in sys.argv
args = [x for x in sys.argv if x != "--still"]
W, H = (1080, 1350) if STILL else (1080, 810)
src, out, top, bottom = args[1], args[2], int(args[3]), int(args[4])
im = Image.open(src).convert("RGB")
cx = int(args[5]) if len(args) > 5 else im.width // 2
if STILL:
    ch = min(int((bottom - top) / 0.47), im.height, int(im.width * 5 / 4))
    cw = int(ch * 4 / 5)
    y0 = max(0, min(top - int(ch * 0.08), im.height - ch))
else:
    ch = min(int((bottom - top) / 0.60), im.height, int(im.width * 3 / 4))
    cw = int(ch * 4 / 3)
    y0 = max(0, min(top - int(ch * 0.05), im.height - ch))
x0 = max(0, min(cx - cw // 2, im.width - cw))
im.crop((x0, y0, x0 + cw, y0 + ch)).resize((W, H), Image.LANCZOS).save(out, quality=95)
print(out, (x0, y0, cw, ch))
