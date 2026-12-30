/**
 * 텔레그램 단발 알림 전송 유틸리티 (시크릿 자동 마스킹 + 타임아웃 적용).
 *
 * Usage: node scripts/tg-note.mjs "메시지 내용"
 */
import { need, redactSecrets } from "../lib/env.mjs";

const text = redactSecrets(process.argv.slice(2).join(" ").trim());
if (!text) throw new Error("전송할 메시지가 필요합니다.");

const body = new URLSearchParams({ chat_id: need("TELEGRAM_CHAT_ID"), text: text.slice(0, 4000) });
const response = await fetch(`https://api.telegram.org/bot${need("TELEGRAM_BOT_TOKEN")}/sendMessage`, {
    method: "POST",
    body,
    signal: AbortSignal.timeout(15000),
});
const payload = await response.json().catch(() => ({}));
console.log(payload.ok ? "전송됨" : `실패: ${redactSecrets(payload.description || response.status)}`);
