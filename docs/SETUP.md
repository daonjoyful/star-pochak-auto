# 설치 및 연동 가이드 (SETUP)

## 1. Meta 개발자 앱 & Instagram 장기 토큰 발급

1. [Meta for Developers](https://developers.facebook.com/apps/)에서 앱 생성 → **Instagram API (Instagram 로그인 포함)** 추가
2. 필수 권한 활성화:
   - `instagram_business_basic`
   - `instagram_business_content_publish`
   - `instagram_business_manage_insights`
3. **2. 액세스 토큰 생성**에서 본인 Instagram 비즈니스/크리에이터 계정 추가 → `토큰 생성` 클릭
4. 발급된 토큰과 Instagram User ID를 `.env`의 `IG_ACCESS_TOKEN`, `IG_USER_ID`에 저장 (`chmod 600 .env`)
5. 연결 확인:
   ```bash
   npm run check
   ```
6. 60일 만료 방지를 위해 크론 또는 macOS `launchd`로 주 1회 `node scripts/refresh-token.mjs`를 실행하세요.

## 2. Cloudflare R2 공개 버킷 설정

Instagram Login API는 로컬 파일 직접 업로드를 지원하지 않으므로 공개 HTTPS URL이 필요합니다.

1. Cloudflare 대시보드 → **R2** → 버킷 생성 (예: `my-cardnews-media`)
2. 버킷 설정에서 **Public Development URL (`r2.dev`)** 또는 커스텀 도메인 활성화
3. 로컬 터미널에서 Wrangler 설치 및 로그인:
   ```bash
   npm install -g wrangler
   wrangler login
   ```
4. `.env`에 `R2_BUCKET`과 `R2_PUBLIC_BASE=https://...` 입력

## 3. Telegram Bot 설정 (미리보기 & 10분 보류)

1. 텔레그램에서 `@BotFather`에게 `/newbot`으로 봇 생성 → `TELEGRAM_BOT_TOKEN` 복사
2. 생성한 봇에게 아무 메시지를 1회 보낸 뒤 `getUpdates`로 본인 `chat.id` 확인 → `TELEGRAM_CHAT_ID`에 입력
3. 그룹 채팅방을 쓸 경우 `.env`의 `TELEGRAM_ALLOWED_USER_IDS`에 관리자 user_id를 쉼표로 지정해 보류 권한을 제한하세요.

## 4. 브랜드 커스터마이징

`config/brand.example.json`을 `config/brand.json`으로 복사한 뒤 항목을 수정합니다.

```json
{
  "brand_name": "MY_MAG",
  "display_name": "마이매거진",
  "handle": "@my_magazine",
  "tagline": "Issues · Trends · News",
  "accent_rgb": [108, 224, 232]
}
```

## 5. 폰트 설치 (권장)

- **macOS**: [Pretendard](https://github.com/orioncactus/pretendard) OTF 파일을 `~/Library/Fonts/`에 설치
- **Linux**: `sudo apt install fonts-noto-cjk` 또는 Pretendard를 `/usr/share/fonts/`에 설치

## 6. 정기 실행 (Cron 예시)

```cron
# 10분마다 10분 경과 미리보기 자동 게시 (07~23시)
*/10 7-23 * * * cd /path/to/insta-cardnews-auto && node scripts/publish.mjs --due >> data/publish.log 2>&1

# 매일 09:05 장기 토큰 주 1회 자동 갱신 체크
5 9 * * * cd /path/to/insta-cardnews-auto && node scripts/refresh-token.mjs >> data/token.log 2>&1

# 6시간마다 인스타 성과 수집 및 요약 리포트 갱신
0 */6 * * * cd /path/to/insta-cardnews-auto && node scripts/insights.mjs --if-older 350 >> data/insights.log 2>&1
```
