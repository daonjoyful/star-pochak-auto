"""
카드뉴스 카드뉴스 → 릴스(9:16, 1080x1920, 15~19초) — 2026-11-18 사용자 "릴스도 같이 올리고".
조회수 분석(10월 말): 뉴스 릴스 1,700~2,600회·도달≈조회(비팔로워 추천) vs 카드뉴스 ~1,000회.
카드(표지 + 정리 카드)를 story_frame.py 9:16 틀에 넣고 장마다 넘김(0.3초 밀어내기) + 저작권 없는 배경음(assets/bgm, Pixabay·Content ID 없음).
글자는 y 250~1600 안(릴스 하단 캡션·오른쪽 버튼에 안 가림). 1장(표지)은 움직이지 않는 사진 그대로 — 영상 효과는 넘김뿐.

Usage: python3 scripts/news_reel.py --hook "한 줄" --out data/feed/<날짜>/n3_reel.mp4 card1.jpg card2.jpg ...
"""
import argparse
import subprocess
import tempfile
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from brand_config import find_bin, load_brand  # noqa: E402

_B = load_brand()

ROOT = Path(__file__).resolve().parent.parent
ap = argparse.ArgumentParser()
ap.add_argument("cards", nargs="+")
ap.add_argument("--out", required=True)
ap.add_argument("--hook", default="")
ap.add_argument("--bgm", default="")
ap.add_argument("--bgm-start", type=float, default=8)
ap.add_argument("--cover", type=float, default=3.0)     # 1장 표지 노출(초)
ap.add_argument("--each", type=float, default=3.3)      # 중간 포토·본문 장당 노출(초)
ap.add_argument("--summary", type=float, default=5.0)   # 텍스트 요약 카드(끝에서 두 번째 장) 노출(초) — 포인트 3줄 읽을 여유
ap.add_argument("--ending", type=float, default=3.5)    # 마지막 팔로우 엔딩 카드 노출(초) — 댓글 질문 읽을 여유
ap.add_argument("--durs", default="")                   # 장별 수동 초 지정 (예: "3.0,3.3,3.5,4.2,2.6")
a = ap.parse_args()

cards = a.cards[:6]  # 릴스는 표지 + 본문/엔딩 최대 6장
XF = 0.3
tmp = Path(tempfile.mkdtemp(prefix="reel_"))
frames = []
for i, c in enumerate(cards):
    out = tmp / f"f{i}.jpg"
    args = [sys.executable, str(ROOT / "scripts/story_frame.py"), c, str(out), "--page", f"{i + 1}/{len(cards)}",
            "--cta", f"{_B['reel_cta']}  ·  {_B['handle']}"]
    if i == 0 and a.hook:
        args += ["--hook", a.hook[:34]]
    subprocess.run(args, check=True, capture_output=True)
    frames.append(out)

if a.durs.strip():
    parsed = [float(x.strip()) for x in a.durs.split(",") if x.strip()]
    durs = [parsed[i] if i < len(parsed) else a.each for i in range(len(frames))]
elif len(frames) >= 5:
    # 5~6장 하이브리드 스토리형(표지 → 현장컷들 → 핵심요약 3줄 → 팔로우 엔딩): 총 약 17~20초
    durs = [a.cover] + [a.each] * (len(frames) - 3) + [a.summary, a.ending]
elif len(frames) == 4:
    durs = [a.cover, a.each, a.summary, a.ending]
else:
    durs = [a.cover] + [a.each] * (len(frames) - 1)
inp = []
for f, d in zip(frames, durs):
    inp += ["-loop", "1", "-t", f"{d + XF:.2f}", "-framerate", "30", "-i", str(f)]
fc, last, off = [], "0:v", 0.0
for i in range(len(frames)):
    fc.append(f"[{i}:v]scale=1080:1920,setsar=1,format=yuv420p[v{i}]")
last = "v0"
for i in range(1, len(frames)):
    off += durs[i - 1]
    fc.append(f"[{last}][v{i}]xfade=transition=slideleft:duration={XF}:offset={off:.2f}[x{i}]")
    last = f"x{i}"
total = sum(durs) + XF
n = len(frames)
ffmpeg_bin = find_bin("ffmpeg", "FFMPEG_BIN")
if a.bgm and Path(a.bgm).exists():
    audio_in = ["-i", a.bgm]
    fc.append(f"[{n}:a]atrim=start={a.bgm_start}:duration={total:.2f},asetpts=PTS-STARTPTS,volume=0.55,afade=t=in:d=0.4,afade=t=out:st={max(0.1, total - 1.2):.2f}:d=1.2[a]")
else:
    audio_in = ["-f", "lavfi", "-t", f"{total:.2f}", "-i", "anullsrc=r=44100:cl=stereo"]
    fc.append(f"[{n}:a]anull[a]")
cmd = [ffmpeg_bin, "-y", "-v", "error", *inp, *audio_in, "-filter_complex", ";".join(fc),
       "-map", f"[{last}]", "-map", "[a]", "-c:v", "libx264", "-profile:v", "high", "-pix_fmt", "yuv420p",
       "-r", "30", "-crf", "22", "-maxrate", "2400k", "-bufsize", "4800k", "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-movflags", "+faststart",
       "-t", f"{total:.2f}", a.out]
subprocess.run(cmd, check=True)
print(f"{a.out} ({total:.1f}초, {n}장, 장별={','.join(f'{d:.1f}s' for d in durs)})")
