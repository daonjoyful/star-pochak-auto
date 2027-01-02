# insta-cardnews-auto

인스타그램 이슈·뉴스 매거진 채널을 위한 **오픈소스 카드뉴스 · 이슈 릴스 · 스토리 자동 제작 및 API 게시 파이프라인**입니다.

LLM 호출 없이 가볍게 속보를 감시하고, **Pillow + FFmpeg**로 **4:5 에디토리얼 카드뉴스 · 9:16 이슈/클립 릴스 · 9:16 인스타 스토리**를 일관된 디자인으로 렌더링한 뒤, **텔레그램 10분 미리보기·보류(Hold)** 워크플로를 거쳐 **Instagram Graph API**로 안전하게 게시합니다.

![insta-cardnews-auto 렌더링 예시 배너](docs/assets/00_showcase_banner.jpg)

---

## 목차

1. [전체 동작 구조](#1-전체-동작-구조)
2. [사전 준비 및 5분 설치](#2-사전-준비-및-5분-설치)
3. [브랜드·환경변수 설정](#3-브랜드환경변수-설정)
4. [단계별 사용 방법 (이미지 예시 포함)](#4-단계별-사용-방법-이미지-예시-포함)
   - [Step 1. 속보·헤드라인 수집](#step-1-속보헤드라인-수집)
   - [Step 2. 4:5 표지 카드뉴스 제작](#step-2-45-표지-카드뉴스-제작)
   - [Step 3. 4:5 본문 정리 카드 & 마지막 장 CTA 카드 제작](#step-3-45-본문-정리-카드--마지막-장-cta-카드-제작)
   - [Step 4. 9:16 인스타 스토리 & 릴스 변환](#step-4-916-인스타-스토리--릴스-변환)
   - [Step 5. 저작권 보호 가드 기반 9:16 클립 릴스 제작](#step-5-저작권-보호-가드-기반-916-클립-릴스-제작)
   - [Step 6. 캡션 린트 점검](#step-6-캡션-린트-점검)
   - [Step 7. 텔레그램 미리보기 → 10분 보류 → 자동 게시](#step-7-텔레그램-미리보기--10분-보류--자동-게시)
   - [Step 8. 성과 수집 & 60일 토큰 자동 갱신](#step-8-성과-수집--60일-토큰-자동-갱신)
   - [Step 9. 릴스 완전 자동 게시 (안전 잠금)](#step-9-릴스-완전-자동-게시-안전-잠금)
5. [폴더·파일 네이밍 규칙](#5-폴더파일-네이밍-규칙)
6. [내장 보안 및 저작권 가드](#6-내장-보안-및-저작권-가드)
7. [자주 묻는 질문 (FAQ)](#7-자주-묻는-질문-faq)

---

## 1. 전체 동작 구조

```mermaid
flowchart LR
    A["1. 속보 감시<br/>breaking_watch.py"] --> B["2. 카드·릴스 렌더링<br/>news_card.py / news_points.py / clip_reel.py"]
    B --> C["3. 캡션 품질 린트<br/>caption_lint.py"]
    C --> D["4. 텔레그램 미리보기<br/>publish.mjs --preview"]
    D -->|"10분 내 '보류' 입력 시"| E["HOLD 파일 생성<br/>게시 자동 중단"]
    D -->|"10분 경과 (이상 없음)"| F["Cloudflare R2 업로드<br/>+ Instagram API 게시"]
    F --> G["5. 스토리 변환 & 성과 집계<br/>--stories / insights.mjs"]
```

| 영역 | 스크립트 | 역할 |
|---|---|---|
| **속보·헤드라인 감시** | `scripts/breaking_watch.py`, `scripts/headlines.py` | 네이버 뉴스·RSS 무LLM 감시 (24시간 누적 매체 수 집계, 중복 제거) |
| **4:5 카드뉴스 제작** | `scripts/portrait_fit.py`, `scripts/news_card.py`, `scripts/news_points.py` | 인물 프레이밍 + 매거진 다크 그라데이션 표지 + 정리 카드 + 마지막 장 CTA |
| **9:16 릴스·스토리** | `scripts/clip_reel.py`, `scripts/news_reel.py`, `scripts/story_frame.py` | 이슈 클립 릴스(저작권·SSRF 자동 차단) 및 9:16 스토리 안전영역 변환 |
| **캡션 품질 린터** | `scripts/caption_lint.py` | 피드 125자 훅 미리보기, 해시태그 5개 제한, 금지어·링크·팔로우 CTA 검사 |
| **API 자동 게시** | `scripts/publish.mjs` | Cloudflare R2 업로드 + 10분 텔레그램 보류 + 인스타 레이트 리밋 쿨다운 |
| **성과 분석·토큰 갱신** | `scripts/insights.mjs`, `scripts/insights_report.py`, `scripts/refresh-token.mjs` | 조회·도달·저장·공유·팔로우 집계 + 60일 장기 토큰 주 1회 자동 연장 |
| **자동 보안 점검** | `scripts/security_check.py` | 시크릿·개인 경로·위험 패턴·보안 가드 누락 여부 검증 |

---

## 2. 사전 준비 및 5분 설치

### 필수 요구 사항
- **Node.js 22 이상** (내장 `process.loadEnvFile` 및 `fetch` 사용)
- **Python 3.9 이상** (`Pillow`, `numpy`)
- **FFmpeg / FFprobe** (영상·릴스 제작 시 필요)
- **yt-dlp** (`clip_reel.py --url` 사용 시 필요)
- **Cloudflare Wrangler CLI** (`npm install -g wrangler && wrangler login`)
- **Pretendard 폰트** (권장, OFL 라이선스 — 미설치 환경에서는 OS 기본 고딕으로 자동 폴백)

### 설치 명령어

```bash
# 1) 저장소 클론
git clone <YOUR_REPO_URL>
cd insta-cardnews-auto

# 2) Python 의존성 설치
pip install -r requirements.txt

# 3) 환경변수·브랜드 설정 파일 복사 (.env는 600 권한 권장)
cp .env.example .env && chmod 600 .env
cp config/brand.example.json config/brand.json

# 4) 보안 점검 실행 (0건 통과 확인)
npm run security-check
```

---

## 3. 브랜드·환경변수 설정

### 1) `config/brand.json` (내 채널 브랜딩 & 발행 정책)
모든 카드뉴스·스토리·릴스·캡션 린터는 이 파일 하나에서 브랜드 정보를 읽어옵니다.

```json
{
  "brand_name": "MY_MAGAZINE",
  "display_name": "마이매거진",
  "handle": "@my_magazine",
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
    "timezone_offset_hours": 9
  }
}
```

### 2) `.env` (API 키·토큰 — 절대 Git 커밋 금지)
상세한 발급 절차는 [docs/SETUP.md](docs/SETUP.md)를 참고하세요.

```bash
# 연결 테스트 (정상 시 계정 user_id, username 출력)
npm run check
```

---

## 4. 단계별 사용 방법 (이미지 예시 포함)

### Step 1. 속보·헤드라인 수집

LLM 없이 네이버 뉴스 섹션과 주요 RSS에서 실시간 속보 후보를 수집합니다.

```bash
# 1) 섹션별 주요 헤드라인 저장 → data/feed/<오늘날짜>/headlines.json
python3 scripts/headlines.py

# 2) 24시간 누적 매체 수 기준 속보 감시 (처음 본 기사만 출력)
python3 scripts/breaking_watch.py
```

---

### Step 2. 4:5 표지 카드뉴스 제작

인물 사진이 있다면 `portrait_fit.py`로 머리~턱 위치를 상단 영역에 맞춘 뒤, `news_card.py --aspect 4:5 --still --no-outro`로 4:5 표지를 생성합니다.

```bash
# (선택) 인물 사진 4:5 안전 프레이밍: <원본> <출력> <머리y> <턱y> <중심x> --still
python3 scripts/portrait_fit.py raw_photo.jpg framed.jpg 120 420 540 --still

# 4:5 표지 카드뉴스 생성 (파이프 '|'로 줄바꿈, --accent-line으로 강조 줄 지정)
python3 scripts/news_card.py \
  --aspect 4:5 --still --no-outro \
  --media framed.jpg \
  --big "2026 기준금리 동결|가계대출 규제 변화|핵심 3가지 정리" \
  --accent-line 3 \
  --tag "경제" \
  --swipe "넘겨서 핵심 보기" \
  --out data/feed/2026-12-15/n1_feed.jpg
```

| 생성 결과 (`01_cover_card.jpg`, 1080×1350) |
|:---:|
| <img src="docs/assets/01_cover_card.jpg" width="420" alt="4:5 표지 카드뉴스 예시" /> |

---

### Step 3. 4:5 본문 정리 카드 & 마지막 장 CTA 카드 제작

`--point` 옵션을 여러 번 넘겨 번호 매긴 본문 정리 카드를 만들고, 마지막 장에는 `--cta`를 추가해 밝은 펄 화이트 팔로우 유도 카드를 하단에 배치합니다.

```bash
# 2장: 본문 정리 카드 (2/3)
python3 scripts/news_points.py \
  --title "오늘 발표 핵심 3가지" \
  --label "KEY POINTS" \
  --point "기준금리 동결 유지 — 물가·환율 변동성 점검 기조 지속" \
  --point "스트레스 DSR 단계별 확대 — 변동금리 대출 한도 체감 축소" \
  --point "실수요자 정책금융 유지 — 보금자리론·디딤돌 요건은 현행 유지" \
  --page "2/3" \
  --out data/feed/2026-12-15/n1_p1.jpg

# 3장: 마무리 요약 + CTA 카드 (3/3)
python3 scripts/news_points.py \
  --title "오늘의 핵심 요약" \
  --label "SUMMARY" \
  --point "변동금리 차주는 스트레스 DSR 적용 시점을 미리 확인하세요" \
  --point "정책금융(보금자리론·디딤돌) 실수요 요건은 현행 유지됩니다" \
  --cta "매일 아침 핵심 경제 이슈 정리, @your_magazine 팔로우해 두세요" \
  --page "3/3" \
  --out data/feed/2026-12-15/n1_p2.jpg
```

| 본문 정리 카드 (`2/3`) | 마지막 장 CTA 카드 (`3/3`) |
|:---:|:---:|
| <img src="docs/assets/02_points_card.jpg" width="380" alt="본문 정리 카드 예시" /> | <img src="docs/assets/04_cta_card.jpg" width="380" alt="마지막 장 CTA 카드 예시" /> |

---

### Step 4. 9:16 인스타 스토리 & 릴스 변환

인스타그램 스토리는 상단 `250px`(프로필 UI)과 하단 `320px`(답장 창)이 가려지므로, `story_frame.py`가 4:5 카드를 안전 영역(`y=250~1600`) 안에 자동 배치하고 상단 훅과 하단 CTA를 얹어줍니다.

```bash
# 4:5 표지 → 9:16 인스타 스토리 변환
python3 scripts/story_frame.py \
  data/feed/2026-12-15/n1_feed.jpg \
  data/feed/2026-12-15/n1_story.jpg \
  --page "1/3" \
  --hook "금리 동결, 내 대출 한도는 어떻게 바뀔까?"

# 여러 장의 카드뉴스 → 슬라이드 넘김 9:16 뉴스 릴스 영상 변환 (BGM 생략 시 무음 트랙 자동 생성)
python3 scripts/news_reel.py \
  --hook "금리 동결 핵심 3가지" \
  --out data/feed/2026-12-15/n1_reel.mp4 \
  data/feed/2026-12-15/n1_feed.jpg \
  data/feed/2026-12-15/n1_p1.jpg \
  data/feed/2026-12-15/n1_p2.jpg
```

| 9:16 스토리 변환 결과 (`03_story_frame.jpg`, 1080×1920) |
|:---:|
| <img src="docs/assets/03_story_frame.jpg" width="320" alt="9:16 인스타 스토리 변환 예시" /> |

---

### Step 5. 저작권 보호 가드 기반 9:16 클립 릴스 제작

`clip_reel.py`는 외부 영상 URL 또는 로컬 영상에서 9:16 매거진형 이슈 릴스를 생성합니다.

- **SSRF 방어**: `http://`·`https://` 공인 도메인만 허용하며 로컬/사설/메타데이터 IP는 차단합니다.
- **저작권 사전 차단 (`COPYRIGHT_BLOCK_RULES`)**: 다운로드 전에 채널명·업로더·제목 메타데이터를 조회해 방송사(KBS·MBC·SBS·JTBC·tvN 등)·음원 MV·OTT·스포츠 중계 소스가 감지되면 **즉시 종료 코드 `2`로 차단**하고 카드뉴스 전환을 권장합니다.

```bash
# 공개 영상 URL로 9:16 이슈 릴스 생성
python3 scripts/clip_reel.py \
  --url "https://www.youtube.com/watch?v=EXAMPLE" \
  --start 10 --duration 15 \
  --big "핵심 제목 첫 줄|강조할 둘째 줄" \
  --tag "이슈" \
  --out data/feed/2026-12-15/n2_reel.mp4
```

---

### Step 6. 캡션 린트 점검

게시 전에 캡션 품질·규칙을 자동 점검합니다. 마지막 줄에 `READY`가 출력되어야 통과입니다.

```bash
# --fix 옵션: 눈에 보이지 않는 제로폭(zero-width) 문자를 자동 제거
python3 scripts/caption_lint.py data/feed/2026-12-15/n1_caption.txt --keywords "기준금리,DSR" --fix
```

점검 항목:
- 피드 `… 더 보기` 앞 **125자 훅 미리보기** 상자 출력
- 첫 글자 해시태그·이모지·인사말 금지 / URL 링크·`출처:` 줄 금지
- 해시태그 **최대 5개** 제한 / 의미 없는 태그(`#좋아요`, `#맞팔`, `#viral` 등) 차단
- 팔로우 유도 문구(또는 브랜드 핸들) 포함 여부 · 상투어 경고 · 문단 길이(5문장 초과) 경고

---

### Step 7. 텔레그램 미리보기 → 10분 보류 → 자동 게시

실수로 잘못된 카드뉴스가 바로 올라가는 것을 막기 위해 **2단계 보류(Hold) 워크플로**를 기본 사용합니다.

```bash
# 1) 발행 가능 간격·일일 한도 확인
npm run gap

# 2) 실제 업로드 없이 파일·장수·해시태그 사전 점검 (--dry-run)
node scripts/publish.mjs --dir data/feed/2026-12-15 --n 1 --dry-run

# 3) 텔레그램으로 카드 전체 + 캡션 미리보기 발송 (n1.pending.json 생성)
node scripts/publish.mjs --dir data/feed/2026-12-15 --n 1 --preview

# 4) 10분 뒤 크론이 자동 실행:
#    - 그사이 텔레그램에 '보류' / 'hold' / 'stop'을 보내면 n1.HOLD 생성 후 게시 중단
#    - 아무 말이 없으면 R2 업로드 + Instagram Graph API 자동 게시
npm run due

# 5) 최근 게시된 카드뉴스 표지를 9:16 스토리로 자동 게시 (4시간 간격, 피드 한도 30건 보존)
npm run stories
```

---

### Step 8. 성과 수집 & 60일 토큰 자동 갱신

```bash
# 최근 게시물 조회·도달·저장·공유·팔로우 수집 + data/feed/insights_summary.md 리포트 생성
npm run insights

# 60일 Instagram 장기 토큰 주 1회 자동 연장 (7일 내 재실행 시 자동 생략, .env 권한 0600 유지)
npm run refresh-token
```

정기 크론(Cron) 및 macOS `launchd` 등록 예시는 [docs/SETUP.md](docs/SETUP.md#6-정기-실행-cron-예시)를 참고하세요.

---

### Step 9. 릴스 완전 자동 게시 (안전 잠금)

`config/brand.json`의 `publishing.reel_auto_publish`가 `true`이고 자동 게시 자격증명이 모두 환경변수로 있을 때, `scripts/auto_reel_pipeline.py`는 릴스를 텔레그램으로 보내는 대신 **인스타그램 릴스로 바로 게시**합니다(`publish.mjs --reel`). 게시 직후에는 같은 영상·캡션·게시 링크를 텔레그램으로 보내 확인·삭제를 돕습니다.

자동 게시 전에는 **하드 스톱 안전 잠금**(`publish.mjs`의 `assertReelPublishAllowed`)이 먼저 돌고, 하나라도 걸리면 업로드·Graph API 호출 없이 종료 코드 1로 멈춥니다.

- `caption_lint.py` FAIL (논란·사생활 금지어, 뉴스 요약문 첫 줄, 저작권 주의 매체, 고위험 인물, 해시태그 규칙 등)
- 훅(`n<N>_hook.txt`)·캡션에 `topic_policy.blocklist` 금지어 포함
- 하루 게시 한도 `publishing.daily_max`(3건) 초과 (`state/delivered_history.json` + `data/feed/<날짜>/` 기록 합산)
- 직전 게시·전달 뒤 최소 간격 `publishing.card_gap_min`(180분) 미달

자동 게시를 못 하면(설정 꺼짐 · 자격증명 없음 · 게시 실패 · 안전 잠금 차단) 지금처럼 텔레그램 수동 업로드용 전달로 돌아갑니다.

클라우드(GitHub Actions)에서 자동 게시하려면 `.github/workflows/star-pochak-reels.yml`에 아래 secrets 전달과 Wrangler 설치가 필요합니다:
`IG_USER_ID`, `IG_ACCESS_TOKEN`, `R2_BUCKET`, `R2_PUBLIC_BASE`, `CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_ACCOUNT_ID`

---

## 5. 폴더·파일 네이밍 규칙

하루 단위 폴더(`data/feed/YYYY-MM-DD/`) 안에 기사 번호(`n1`, `n2`, …)별로 파일을 두면 `publish.mjs`가 자동으로 묶어 게시합니다.

```text
data/feed/2026-12-15/
├── n1_feed.jpg         # [필수] 1장 표지 (4:5, 1080×1350)
├── n1_p1.jpg           # [선택] 2장 본문 정리 카드
├── n1_p2.jpg           # [선택] 3장 마무리/CTA 카드 (총 최대 10장)
├── n1_caption.txt      # [필수] 캡션 (해시태그 최대 5개, 2,200자 이내)
├── n1_alt.txt          # [선택] 슬라이드별 대체 텍스트(alt_text, 줄바꿈 구분)
├── n1_hook.txt         # [선택] 스토리/릴스 상단 한 줄 훅 (미작성 시 캡션 첫 줄 사용)
├── n1.pending.json     # [자동] --preview 실행 시 생성 (10분 대기 상태)
├── n1.HOLD             # [자동/수동] 존재하면 게시 건너뜀 (release_at=<ISO>로 예약 해제 가능)
└── n1.posted.json      # [자동] 게시 완료 기록 (mediaId, permalink, 시각)
```

---

## 6. 내장 보안 및 저작권 가드

자세한 보안 정책은 [SECURITY.md](SECURITY.md)를 확인하세요.

- **자동 보안 스캐너**: `npm run security-check` (`scripts/security_check.py`)로 시크릿·개인 경로·위험 실행 패턴·필수 보안 가드를 원클릭 검증 (GitHub Actions CI 연동)
- **시크릿 자동 마스킹 (`redactSecrets`)**: API 예외·로그·텔레그램 알림에 토큰 문자열 노출 원천 차단
- **SSRF 방어 (`validate_public_url`)**: `clip_reel.py --url`의 사설·로컬·클라우드 메타데이터 IP 및 비HTTP 스킴 차단
- **경로 탈출·정규식 인젝션 방어**: `resolveSafePath()` + `requirePositiveInt()` 적용
- **저작권 차단 가드**: 방송사·케이블·뉴스·OTT·음원 MV 사전 메타데이터 차단 (종료 코드 `2`)
- **레이트 리밋 쿨다운**: Instagram API 제한 감지 시 `ig_cooldown.json`으로 1시간 → 2시간 → 4시간 지수 백오프 자동 휴식

---

## 7. 자주 묻는 질문 (FAQ)

**Q. 인스타그램에서 `too many actions` 오류가 나면 어떻게 되나요?**  
`publish.mjs`가 자동으로 `ig_cooldown.json`에 쿨다운(1→2→4시간)을 기록하고 텔레그램으로 알린 뒤, 쿨다운이 끝날 때까지 API 호출을 멈춥니다.

**Q. 10분 미리보기 중 게시를 막고 싶으면 어떻게 하나요?**  
미리보기를 받은 텔레그램 채팅방에 `보류` (또는 `hold`, `stop`)라고 보내면 다음 `--due` 실행 시 `n<번호>.HOLD` 파일을 만들고 게시를 중단합니다.

**Q. 특정 시간에 예약 게시할 수 있나요?**  
`n<번호>.HOLD` 파일 안에 `release_at=2026-12-15T12:00:00+09:00` 한 줄을 넣어두면 해당 시각 이후 첫 `--due` 실행이 자동으로 보류를 해제하고 게시합니다.

**Q. 60일 토큰이 만료되지 않게 하려면?**  
크론이나 macOS `launchd`에 `npm run refresh-token`을 매일 1회 등록해 두면, 마지막 갱신으로부터 7일이 지날 때마다 자동으로 60일 유효기간을 연장합니다.

---

## 라이선스

[MIT License](LICENSE)
