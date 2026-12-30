"""
Python 스크립트 공용 브랜드 설정 · 환경변수 · 바이너리 탐색 · 보안(SSRF/시크릿 마스킹) 유틸.
"""
from __future__ import annotations

import ipaddress
import json
import os
import re
import shutil
import socket
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent.parent

DEFAULT_BRAND = {
    "brand_name": "YOUR_MAGAZINE",
    "display_name": "마이매거진",
    "handle": "@your_magazine",
    "tagline": "Issues · Trends · News",
    "footer_cta": "매일 핵심 이슈 요약",
    "story_cta": "전체 기사는 피드에서",
    "reel_cta": "팔로우하면 속보 먼저",
    "accent_rgb": [108, 224, 232],
    "accent_bright_rgb": [134, 234, 242],
    "r2_prefix": "cardnews",
    "publishing": {
        "daily_max": 16,
        "card_gap_min": 60,
        "wait_minutes": 10,
        "feed_quota_reserve": 30,
        "story_every_hours": 4,
        "story_max_per_batch": 3,
        "max_hashtags": 5,
        "timezone_offset_hours": 9,
    },
}


def load_brand() -> dict:
    """config/brand.json(없으면 config/brand.example.json)을 읽어 반환한다."""
    for rel in ("config/brand.json", "config/brand.example.json"):
        p = ROOT / rel
        if p.exists():
            try:
                loaded = json.loads(p.read_text(encoding="utf-8"))
                merged = dict(DEFAULT_BRAND)
                merged.update(loaded)
                pub = dict(DEFAULT_BRAND["publishing"])
                pub.update(loaded.get("publishing", {}))
                merged["publishing"] = pub
                return merged
            except Exception:
                break
    return dict(DEFAULT_BRAND)


def load_env() -> dict[str, str]:
    """프로젝트 루트 .env와 현재 프로세스 환경변수를 안전하게 병합해 반환한다."""
    env = dict(os.environ)
    env_file = ROOT / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            k, v = s.split("=", 1)
            env.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    return env


def data_root() -> Path:
    """데이터 기본 경로 반환 (기본: <ROOT>/data/feed)."""
    custom = load_env().get("DATA_DIR", "").strip()
    return (ROOT / custom).resolve() if custom else (ROOT / "data" / "feed")


def find_bin(name: str, env_key: str | None = None) -> str:
    """환경변수 → PATH(shutil.which) → OS 표준 설치 경로 순으로 바이너리를 찾는다."""
    if env_key:
        override = load_env().get(env_key, "").strip()
        if override and Path(override).exists():
            return override
    found = shutil.which(name)
    if found:
        return found
    for prefix in ("/opt/homebrew/bin", "/usr/local/bin", "/usr/bin"):
        cand = Path(prefix) / name
        if cand.exists():
            return str(cand)
    if os.name == "nt":
        local_app = Path(os.environ.get("LOCALAPPDATA", ""))
        exe = name if name.lower().endswith(".exe") else f"{name}.exe"
        wg_link = local_app / "Microsoft" / "WinGet" / "Links" / exe
        if wg_link.exists():
            return str(wg_link)
        wg_pkgs = local_app / "Microsoft" / "WinGet" / "Packages"
        if wg_pkgs.exists():
            for cand in wg_pkgs.glob(f"**/{exe}"):
                return str(cand)
    raise RuntimeError(f"{name} 바이너리를 찾지 못했습니다. PATH에 설치하거나 .env의 {env_key or name.upper()+'_BIN'}을 지정해 주세요.")


def redact_secrets(text: str) -> str:
    """로그/오류 문자열에서 토큰·봇 시크릿을 마스킹한다."""
    s = str(text or "")
    s = re.sub(r"access_token=[^&\s\"']+", "access_token=[REDACTED]", s, flags=re.I)
    s = re.sub(r"bot\d+:[A-Za-z0-9_-]{20,}", "bot[REDACTED]", s)
    s = re.sub(r"\b(?:IGAA|IGQV|EAAG|EAA)[A-Za-z0-9_-]{20,}\b", "[REDACTED_TOKEN]", s)
    return s


def validate_public_url(url: str) -> str:
    """SSRF 방어: http/https 외부 공인 호스트만 허용하고 로컬·사설·메타데이터 IP를 차단한다."""
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https"):
        raise ValueError(f"허용되지 않은 URL 스킴입니다 (http/https만 허용): {parsed.scheme or '없음'}")
    host = (parsed.hostname or "").strip().lower()
    if not host or host in ("localhost", "ip6-localhost", "metadata.google.internal"):
        raise ValueError(f"내부 호스트 URL은 허용되지 않습니다: {host}")
    if host.endswith(".local") or host.endswith(".internal"):
        raise ValueError(f"내부 도메인 URL은 허용되지 않습니다: {host}")
    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise ValueError(f"호스트를 확인할 수 없습니다 ({host}): {exc}") from exc
    for info in infos:
        ip_str = info[4][0]
        ip = ipaddress.ip_address(ip_str)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            raise ValueError(f"사설/로컬/예약 IP로의 요청은 보안상 차단됩니다 ({host} -> {ip_str})")
    return url.strip()
