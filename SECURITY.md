# Security Policy

## 보안 설계 원칙

`insta-cardnews-auto`는 외부 API(Instagram Graph API, Cloudflare R2, Telegram Bot API)와 미디어 도구(FFmpeg, yt-dlp)를 자동 실행하므로 다음 보안 방어선을 기본 내장합니다.

1. **시크릿 비노출 및 최소 권한**
   - `.env` 및 `config/brand.json`은 `.gitignore`로 커밋을 원천 차단합니다.
   - `scripts/refresh-token.mjs`는 `.env` 갱신 시 파일 권한을 `0600`으로 유지하며 토큰 값을 출력하지 않습니다.
   - `lib/env.mjs`의 `redactSecrets()`가 모든 API 오류·텔레그램 경고에서 `access_token`, Telegram 봇 토큰, Meta 토큰 패턴을 자동 마스킹합니다.
2. **입력값 및 경로 검증**
   - `scripts/publish.mjs`는 `--dir`에 `resolveSafePath()`를 적용해 프로젝트 기준 디렉터리 외부로의 경로 탈출(`../`)을 차단합니다.
   - `--n` 인자는 `requirePositiveInt()`로 양의 정수만 허용해 파일명·정규식 인젝션을 방지합니다.
3. **SSRF(서버 측 요청 위조) 방어**
   - `scripts/brand_config.py`의 `validate_public_url()`이 `clip_reel.py --url` 실행 전에 URL 스킴(`http`/`https`만 허용)과 DNS 해석 결과를 검사해 `localhost`, `127.0.0.0/8`, `169.254.169.254`, RFC1918 사설 IP, IPv6 루프백/링크로컬 주소를 차단합니다.
4. **텔레그램 보류(Hold) 명령 권한 제어**
   - `publish.mjs`는 설정된 `TELEGRAM_CHAT_ID` 일치 여부를 필수 검증하며, 그룹 채팅 사용 시 `.env`의 `TELEGRAM_ALLOWED_USER_IDS` 화이트리스트로 명령 허용 사용자를 제한할 수 있습니다.
5. **공급망 및 명령 실행 안전성**
   - Python/Node 서브프로세스는 전부 인자 배열(`execFileSync` / `subprocess.run([...])`)을 사용하며 `shell=True`·`execSync`·`eval`을 금지합니다.
   - Cloudflare R2 업로드 시 원격 미고정 패키지를 내려받는 `npx --yes wrangler@latest`를 사용하지 않고 로컬 설치된 `wrangler` 바이너리(`WRANGLER_BIN`)만 호출합니다.
6. **저작권 보호 가드**
   - `scripts/clip_reel.py`는 방송사·케이블·뉴스·음원 레이블 MV·OTT·스포츠 중계 소스를 사전 메타데이터 단계에서 자동 차단합니다.

## 자동 보안 점검 실행

코드를 수정하거나 저장소를 공개하기 전에 반드시 아래 점검을 통과해야 합니다.

```bash
python3 scripts/security_check.py
```

## 취약점 제보

보안 취약점을 발견하신 경우 공개 이슈 대신 저장소 보안 권고(GitHub Security Advisories) 또는 관리자에게 비공개로 제보해 주세요. 실제 API 키·토큰·개인정보는 제보 내용에 포함하지 마세요.
