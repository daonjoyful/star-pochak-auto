#!/usr/bin/env python3
"""
오픈소스 공개 전 자동 보안 점검기 (Secret / PII / 개인 경로 / 위험 패턴 / 저작권 가드 검사).

Usage: python3 scripts/security_check.py
종료 코드: 0 = PASS, 1 = FAIL (공개 전 반드시 수정 필요)
"""
from __future__ import annotations

import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent

SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", "data", "backups"}
TEXT_EXTS = {".py", ".mjs", ".js", ".ts", ".json", ".md", ".yml", ".yaml", ".sh", ".txt", ".example", ""}

# 1) 절대 포함되어서는 안 되는 시크릿·개인정보·하드코딩 패턴
FORBIDDEN_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("Instagram/Meta Access Token", re.compile(r"\b(?:IGAA|IGQV|EAAG|EAA)[A-Za-z0-9_-]{20,}\b")),
    ("Telegram Bot Token", re.compile(r"\b\d{8,11}:[A-Za-z0-9_-]{30,}\b")),
    ("AWS / Cloud Access Key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("OpenAI / Anthropic / Generic Secret Key", re.compile(r"\b(?:sk-[A-Za-z0-9_-]{20,}|ghp_[A-Za-z0-9]{30,}|xoxb-[0-9-]+)\b")),
    ("Private Key Block", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
    ("Hardcoded Local User Path", re.compile(r"(?:/Users/[A-Za-z0-9_.-]+|/home/[A-Za-z0-9_.-]+|C:\\Users\\[A-Za-z0-9_.-]+)")),
    ("Private Brand Residue (postincome/gamsungstay)", re.compile(r"(?:postincome|gamsungstay|포스트인컴|감성숙소)", re.I)),
    ("Private R2 Domain", re.compile(r"https://pub-[a-f0-9]{16,}\.r2\.dev", re.I)),
    ("Unpinned Supply-Chain npx @latest", re.compile(r"npx\s+--yes\s+\S+@latest")),
    ("Unsafe Shell Execution (shell=True / execSync)", re.compile(r"(?:shell\s*=\s*True|\bexecSync\s*\(|\bos\.system\s*\()")),
]

# 2) 반드시 존재해야 하는 보안 방어선 체크
REQUIRED_GUARDS: list[tuple[str, str, str]] = [
    (".gitignore", r"^\.env$", ".gitignore에 .env 차단이 있어야 합니다."),
    ("lib/env.mjs", r"redactSecrets", "lib/env.mjs에 시크릿 마스킹(redactSecrets)이 있어야 합니다."),
    ("lib/env.mjs", r"resolveSafePath", "lib/env.mjs에 경로 탈출 방지(resolveSafePath)가 있어야 합니다."),
    ("scripts/brand_config.py", r"validate_public_url", "brand_config.py에 SSRF 방지(validate_public_url)가 있어야 합니다."),
    ("scripts/clip_reel.py", r"COPYRIGHT_BLOCK_RULES", "clip_reel.py에 방송사·음원 저작권 차단 가드가 있어야 합니다."),
    ("scripts/clip_reel.py", r"validate_public_url", "clip_reel.py에 URL SSRF 검증 호출이 있어야 합니다."),
    ("scripts/publish.mjs", r"assertReelPublishAllowed", "publish.mjs에 릴스 자동 게시 안전 잠금(assertReelPublishAllowed)이 있어야 합니다."),
    ("scripts/publish.mjs", r"caption_lint\.py", "publish.mjs의 자동 게시가 caption_lint를 호출해야 합니다."),
]


def iter_repo_files() -> list[pathlib.Path]:
    out = []
    for p in ROOT.rglob("*"):
        if any(part in SKIP_DIRS for part in p.parts):
            continue
        if p.is_file():
            out.append(p)
    return sorted(out)


def main() -> int:
    findings: list[str] = []

    # A) 실수 커밋 금지 파일 존재 여부 점검
    for banned in (".env", ".env.local", "config/brand.json"):
        if (ROOT / banned).exists():
            findings.append(f"[WARN/LOCAL] 민감/로컬 파일 발견(공개 전 제외 확인): {banned}")

    # B) 전 파일 시크릿·개인경로·위험패턴 스캔
    self_path = pathlib.Path(__file__).resolve()
    scanned = 0
    for f in iter_repo_files():
        if f.resolve() == self_path:
            continue
        if f.suffix.lower() not in TEXT_EXTS and f.name not in (".gitignore", ".env.example", "LICENSE"):
            continue
        try:
            text = f.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        scanned += 1
        rel = f.relative_to(ROOT)
        is_doc = f.suffix.lower() in {".md", ".txt"}
        for label, pat in FORBIDDEN_PATTERNS:
            if is_doc and ("Shell Execution" in label or "Supply-Chain" in label):
                continue
            for m in pat.finditer(text):
                line_no = text.count("\n", 0, m.start()) + 1
                findings.append(f"[FAIL] {rel}:{line_no} — {label}")

    # C) 필수 보안 가드 존재 검증
    for rel_path, pat, msg in REQUIRED_GUARDS:
        target = ROOT / rel_path
        if not target.exists():
            findings.append(f"[FAIL] 필수 파일 누락: {rel_path}")
            continue
        txt = target.read_text(encoding="utf-8", errors="ignore")
        if not re.search(pat, txt, re.M):
            findings.append(f"[FAIL] 보안 가드 누락 ({rel_path}): {msg}")

    fails = [x for x in findings if x.startswith("[FAIL]")]
    warns = [x for x in findings if not x.startswith("[FAIL]")]

    print(f"=== Open-Source Security Check ({scanned} files scanned) ===")
    for item in findings:
        print(" ", item)

    if fails:
        print(f"\nRESULT: FAIL ({len(fails)} critical findings)")
        return 1
    print(f"\nRESULT: PASS (0 critical findings, {len(warns)} notices)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
