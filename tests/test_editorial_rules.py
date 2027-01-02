"""스타포착 에디토리얼 규칙 점검 (표준 unittest · 네트워크/API 키 불필요).

실행: python3 -m unittest discover -s tests -v
점검 범위: 연예 전용 수집원 · 논란/사생활 차단어 · 인용/질문 훅 · 댓글 질문 CTA 허용 · 요약문 첫 줄 거부 · 분량/노출 규칙.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

KST = timezone(timedelta(hours=9))

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import headlines  # noqa: E402
import auto_reel_pipeline as pipeline  # noqa: E402

GOOD_CAPTION = "\n".join([
    '"오래전부터 알고 지냈어요" 박보영·공명, 열애 인정?',
    '두 사람의 소속사는 2일 "좋은 감정으로 만남을 이어가고 있다"며 공식 입장을 냈습니다.',
    '두 사람은 올해 초 한 예능 프로그램에서 인연을 맺은 뒤 조심스럽게 만남을 이어온 것으로 알려졌습니다.',
    '배우 커플 공개 열애 소식, 이 한 장으로 정리 끝.',
    '여러분은 두 사람, 잘 어울린다고 보시나요? 댓글로 알려주세요.',
    '매일 가장 빠른 연예·이슈, @star.pochak 팔로우해 두세요.',
    '#박보영 #공명 #열애 #공식입장',
])

GOOD_CHOSEN = {"title": "박보영·공명 열애 인정", "body": "본문", "url": "https://news.sbs.co.kr/news/endPage.do?news_id=1"}


def good_plan() -> dict:
    return {
        "candidate_index": 0,
        "tag": "연예 이슈",
        "cover_lines": ['"오래전부터 알고 지냈어요"', "박보영·공명 [열애 인정]", "두 사람의 관계는?"],
        "hook": '"오래전부터 알고 지냈어요" 박보영·공명?',
        "photo_captions": ["두 사람의 공식 입장 전문", "예능에서 첫 인연을 맺은 순간"],
        "points_label": "핵심 정리",
        "points_title": "박보영·공명 열애",
        "points": [
            "박보영·공명 양측 열애 공식 인정",
            '소속사 "좋은 감정으로 만남 이어가"',
            "올해 초 예능서 인연, 차기작 기대",
        ],
        "ending_question": "두 사람, 잘 어울리나요?",
        "caption": GOOD_CAPTION,
        "music_hint": "밝은 K-POP",
        "keywords": ["박보영", "공명", "열애"],
    }


class HeadlinesEntertainmentOnlyTest(unittest.TestCase):
    def test_sources_are_entertainment_only(self):
        self.assertEqual(len(headlines.SOURCES), 4)
        for site, section, url in headlines.SOURCES:
            self.assertIn("연예", section)
            self.assertNotIn("/section/103", url)
            self.assertNotIn("/section/102", url)
            self.assertNotIn("sc=soc", url)

    def test_controversy_and_private_life_titles_blocked(self):
        base = "https://news.sbs.co.kr/news/endPage.do?news_id=1"
        for title in [
            "하츠웨이브 사생활 논란 확산",
            "배우 A, 전 매니저 폭로에 입장",
            "가수 B 불륜 의혹 제기",
            "배우 C 음주운전 적발",
            "스타 D 이혼 소식",
            "아이돌 E 학폭 의혹",
            "배우 F 피소…채무 분쟁",
            "가수 G 마약 혐의",
        ]:
            self.assertTrue(headlines.is_blocked(title, base), title)

    def test_neutral_entertainment_titles_allowed(self):
        base = "https://news.sbs.co.kr/news/endPage.do?news_id=2"
        for title in [
            "박보영·공명 열애 인정",
            "아이유 컴백 공식 발표",
            "2026 연기대상 대상 수상",
            "드라마 첫 방송 시청률 1위",
            "영화 박스오피스 500만 돌파",
            "예능 출연진 캐스팅 확정",
        ]:
            self.assertFalse(headlines.is_blocked(title, base), title)

    def test_blocked_media_and_high_risk_still_apply(self):
        self.assertTrue(headlines.is_blocked("연예 소식", "https://www.ytn.co.kr/_ln/1.html"))
        self.assertTrue(headlines.is_blocked("지드래곤 새 앨범", "https://news.sbs.co.kr/news/endPage.do?news_id=3"))


class PipelineQualityGateTest(unittest.TestCase):
    def test_good_plan_passes(self):
        self.assertEqual(pipeline.validate_plan(good_plan(), GOOD_CHOSEN), [])

    def test_summary_ending_first_line_rejected(self):
        for ending in ["박보영·공명 열애 소식이 전해졌습니다.", "두 사람이 열애를 인정했다고 밝혔습니다."]:
            plan = good_plan()
            lines = GOOD_CAPTION.split("\n")
            lines[0] = ending
            plan["caption"] = "\n".join(lines)
            issues = pipeline.validate_plan(plan, GOOD_CHOSEN)
            self.assertTrue(any("뉴스 요약문" in i for i in issues), issues)

    def test_summary_ending_hook_rejected(self):
        plan = good_plan()
        plan["hook"] = "박보영·공명 열애 인정 소식이 전해졌습니다"
        issues = pipeline.validate_plan(plan, GOOD_CHOSEN)
        self.assertTrue(any("hook" in i and "요약문" in i for i in issues), issues)

    def test_hook_without_quote_or_question_rejected(self):
        plan = good_plan()
        plan["hook"] = "박보영·공명 열애 공식 인정"
        plan["cover_lines"] = ["박보영·공명", "[열애 인정]", "두 사람의 만남"]
        issues = pipeline.validate_plan(plan, GOOD_CHOSEN)
        self.assertTrue(any("인용" in i for i in issues), issues)

    def test_controversy_keywords_rejected(self):
        plan = good_plan()
        plan["points"][0] = "박보영·공명 사생활 논란 확산"
        issues = pipeline.validate_plan(plan, GOOD_CHOSEN)
        self.assertTrue(any("금지어" in i and "사생활" in i for i in issues), issues)

    def test_point_card_concise_limit(self):
        plan = good_plan()
        plan["points"][0] = "박보영과 공명이 오랜 시간 좋은 감정으로 만남을 이어왔다고 공식 인정했다"
        issues = pipeline.validate_plan(plan, GOOD_CHOSEN)
        self.assertTrue(any("30자" in i for i in issues), issues)

    def test_ending_question_short_limit(self):
        plan = good_plan()
        plan["ending_question"] = "이 소식 어떻게 보셨나요? 의견을 들려주세요!"
        issues = pipeline.validate_plan(plan, GOOD_CHOSEN)
        self.assertTrue(any("ending_question" in i for i in issues), issues)

    def test_comment_question_required(self):
        plan = good_plan()
        plan["caption"] = GOOD_CAPTION.replace(
            "여러분은 두 사람, 잘 어울린다고 보시나요? 댓글로 알려주세요.",
            "두 사람의 만남을 응원하는 분위기입니다.",
        )
        issues = pipeline.validate_plan(plan, GOOD_CHOSEN)
        self.assertTrue(any("댓글 질문" in i or "물음표" in i for i in issues), issues)

    def test_caption_length_window(self):
        plan = good_plan()
        lines = GOOD_CAPTION.split("\n")
        lines.insert(1, " ".join(["추가 사실입니다."] * 40))
        plan["caption"] = "\n".join(lines)
        self.assertTrue(any("200~400" in i for i in pipeline.validate_plan(plan, GOOD_CHOSEN)))
        plan2 = good_plan()
        plan2["caption"] = '"박보영·공명 열애 인정?"\n저장 이유 한 줄.\n댓글로 알려주세요?\n@star.pochak 팔로우해 두세요.\n#박보영 #공명 #열애 #인정'
        self.assertTrue(any("200~400" in i for i in pipeline.validate_plan(plan2, GOOD_CHOSEN)))

    def test_sanitize_caption_single_line_follow(self):
        cap = "\n".join([
            '"오래전부터 알고 지냈어요" 박보영·공명, 열애 인정?',
            "두 사람의 소속사가 공식 입장을 냈습니다.",
            "#박보영 #공명 #열애 #공식입장",
        ])
        out = pipeline.sanitize_caption(cap, hook='"오래전부터 알고 지냈어요" 박보영·공명?')
        self.assertNotIn("\n\n", out)
        lines = out.strip().split("\n")
        self.assertTrue(lines[-1].startswith("#"))
        self.assertIn("팔로우", lines[-2])
        self.assertIn("@star.pochak", lines[-2])

    def test_config_daily_limits_and_schedule(self):
        brand = json.loads((ROOT / "config" / "brand.json").read_text(encoding="utf-8"))
        self.assertEqual(brand["publishing"]["daily_max"], 3)
        self.assertEqual(brand["publishing"]["card_gap_min"], 180)
        for w in ["사생활", "폭로", "불륜", "성범죄", "폭행", "마약", "음주운전", "사기", "피소", "채무", "이혼", "학폭", "의혹"]:
            self.assertIn(w, brand["topic_policy"]["blocklist"])
        wf = (ROOT / ".github" / "workflows" / "star-pochak-reels.yml").read_text(encoding="utf-8")
        self.assertIn('cron: "11 0 * * *"', wf)   # 09:11 KST
        self.assertIn('cron: "11 3 * * *"', wf)   # 12:11 KST
        self.assertNotIn("41 2,7,12", wf)
        self.assertNotIn("0,5,10", wf)
        self.assertIn("workflow_dispatch:", wf)

    def test_reel_timing_defaults(self):
        src = (SCRIPTS / "news_reel.py").read_text(encoding="utf-8")
        self.assertRegex(src, r'"--summary",\s*type=float,\s*default=5\.0')
        self.assertRegex(src, r'"--ending",\s*type=float,\s*default=3\.5')


class CaptionLintTest(unittest.TestCase):
    def _run(self, text: str) -> tuple[int, str]:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "cap.txt"
            p.write_text(text + "\n", encoding="utf-8")
            r = subprocess.run([sys.executable, str(SCRIPTS / "caption_lint.py"), str(p)],
                               capture_output=True, text=True)
            return r.returncode, r.stdout

    def test_good_caption_ready_comment_cta_allowed(self):
        code, out = self._run(GOOD_CAPTION)
        self.assertEqual(code, 0, out)
        self.assertIn("READY", out.strip().splitlines()[-1])
        self.assertNotIn("행동 요청", out)

    def test_comment_plus_save_plus_follow_is_three_ctuas_warn_only(self):
        # 댓글 질문 + 저장 요청 + 팔로우 = 3개 → 경고(실패 아님)
        cap = GOOD_CAPTION.replace("이 한 장으로 정리 끝.", "이 한 장 저장해 두세요.")
        code, out = self._run(cap)
        self.assertEqual(code, 0, out)
        self.assertIn("행동 요청 3개", out)

    def test_controversy_keyword_fails(self):
        cap = GOOD_CAPTION.replace("열애 인정?", "열애 인정? 사생활 논란까지?")
        code, out = self._run(cap)
        self.assertEqual(code, 1, out)
        self.assertIn("논란·사생활 금지어", out)

    def test_summary_first_line_fails(self):
        lines = GOOD_CAPTION.split("\n")
        lines[0] = "박보영·공명 열애 소식이 전해졌습니다."
        code, out = self._run("\n".join(lines))
        self.assertEqual(code, 1, out)
        self.assertIn("뉴스 요약문", out)


class ReelAutoPublishGateTest(unittest.TestCase):
    """릴스 자동 게시 안전 잠금(publish.mjs --reel): caption_lint FAIL·금지어·하루 한도·발행 간격이면 게시하지 않는다."""

    def setUp(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node 실행 파일이 없어 publish.mjs 게이트 테스트를 건너뜁니다")
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.data_dir = self.tmp / "data"
        self.data_dir.mkdir()
        self.history = self.tmp / "history.json"
        self.history.write_text("[]", encoding="utf-8")
        self.feed_dir = ROOT / "data" / "feed" / f"_gate_test_{uuid.uuid4().hex[:8]}"
        self.feed_dir.mkdir(parents=True, exist_ok=True)
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        shutil.rmtree(self.feed_dir, ignore_errors=True)
        self._tmp.cleanup()
        for parent in (ROOT / "data" / "feed", ROOT / "data"):
            try:
                parent.rmdir()  # 비어 있을 때만 지워짐(다른 데이터가 있으면 그대로)
            except OSError:
                pass

    def _write_feed(self, caption: str, hook: str = '"오래전부터 알고 지냈어요" 박보영·공명?') -> None:
        (self.feed_dir / "n1_caption.txt").write_text(caption + "\n", encoding="utf-8")
        (self.feed_dir / "n1_hook.txt").write_text(hook + "\n", encoding="utf-8")

    def _gate(self) -> subprocess.CompletedProcess:
        env = dict(os.environ)
        env.update({
            "TZ": "Asia/Seoul",
            "PYTHON_BIN": sys.executable,
            "DATA_DIR": str(self.data_dir),
            "DELIVERED_HISTORY_FILE": str(self.history),
        })
        return subprocess.run(
            [shutil.which("node"), str(SCRIPTS / "publish.mjs"), "--reel", "--reel-gate-only",
             "--dir", str(self.feed_dir), "--n", "1"],
            capture_output=True, text=True, env=env, cwd=ROOT,
        )

    def test_valid_caption_passes_gate(self):
        self._write_feed(GOOD_CAPTION)
        r = self._gate()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("안전 잠금 통과", r.stdout)

    def test_controversy_caption_blocks_publish(self):
        self._write_feed(GOOD_CAPTION.replace("열애 인정?", "열애 인정? 사생활 논란까지?"))
        r = self._gate()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("자동 게시 차단", r.stderr)
        self.assertIn("caption_lint FAIL", r.stderr)
        self.assertFalse((self.feed_dir / "n1_reel.posted.json").exists())

    def test_summary_first_line_blocks_publish(self):
        lines = GOOD_CAPTION.split("\n")
        lines[0] = "박보영·공명 열애 소식이 전해졌습니다."
        self._write_feed("\n".join(lines))
        r = self._gate()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("caption_lint FAIL", r.stderr)

    def test_hook_blocklist_blocks_publish(self):
        self._write_feed(GOOD_CAPTION, hook="마약 혐의 터진 배우?")
        r = self._gate()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("논란·사생활 금지어", r.stderr)

    def test_daily_max_blocks_publish(self):
        self._write_feed(GOOD_CAPTION)
        today = datetime.now(KST).strftime("%Y-%m-%d")
        entries = [
            {"date": today, "delivered_at": f"{today}T0{i}:00:00+09:00", "title": f"t{i}", "url": f"u{i}"}
            for i in range(1, 4)
        ]
        self.history.write_text(json.dumps(entries, ensure_ascii=False), encoding="utf-8")
        r = self._gate()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("하루 한도", r.stderr)

    def test_card_gap_blocks_publish(self):
        self._write_feed(GOOD_CAPTION)
        recent = (datetime.now(KST) - timedelta(minutes=30)).isoformat(timespec="seconds")
        self.history.write_text(
            json.dumps([{"date": recent[:10], "delivered_at": recent, "title": "t", "url": "u"}], ensure_ascii=False),
            encoding="utf-8",
        )
        r = self._gate()
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("간격 미달", r.stderr)

    def test_yesterdays_history_does_not_block(self):
        self._write_feed(GOOD_CAPTION)
        yesterday = (datetime.now(KST) - timedelta(days=1)).isoformat(timespec="seconds")
        entries = [{"date": yesterday[:10], "delivered_at": yesterday, "title": f"t{i}", "url": f"u{i}"} for i in range(3)]
        self.history.write_text(json.dumps(entries, ensure_ascii=False), encoding="utf-8")
        r = self._gate()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("안전 잠금 통과", r.stdout)


class ReelAutoPublishConfigTest(unittest.TestCase):
    def test_brand_reel_auto_publish_enabled(self):
        brand = json.loads((ROOT / "config" / "brand.json").read_text(encoding="utf-8"))
        self.assertIs(brand["publishing"].get("reel_auto_publish"), True)

    def test_pipeline_requires_all_publish_credentials(self):
        self.assertEqual(
            set(pipeline.REEL_PUBLISH_ENV_KEYS),
            {"IG_USER_ID", "IG_ACCESS_TOKEN", "R2_BUCKET", "R2_PUBLIC_BASE", "CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID"},
        )
        full = {k: "x" for k in pipeline.REEL_PUBLISH_ENV_KEYS}
        self.assertTrue(pipeline.reel_auto_publish_enabled(full))
        self.assertFalse(pipeline.reel_auto_publish_enabled({}))
        for key in pipeline.REEL_PUBLISH_ENV_KEYS:
            partial = dict(full)
            partial[key] = ""
            self.assertFalse(pipeline.reel_auto_publish_enabled(partial), key)

    def test_pipeline_auto_publish_off_when_config_false(self):
        original = pipeline.BRAND["publishing"].get("reel_auto_publish")
        try:
            pipeline.BRAND["publishing"]["reel_auto_publish"] = False
            self.assertFalse(pipeline.reel_auto_publish_enabled({k: "x" for k in pipeline.REEL_PUBLISH_ENV_KEYS}))
        finally:
            pipeline.BRAND["publishing"]["reel_auto_publish"] = original


if __name__ == "__main__":
    unittest.main()
