/**
 * Instagram 60일 장기 토큰 자동 갱신 → .env의 IG_ACCESS_TOKEN 교체 (권한 0600, 값 출력 금지).
 *
 * Usage: node scripts/refresh-token.mjs [--force]
 */
import fs from "node:fs";
import path from "node:path";
import { ROOT, dataRoot, flag } from "../lib/env.mjs";
import { refreshToken } from "../lib/instagram.mjs";

const base = dataRoot();
fs.mkdirSync(base, { recursive: true });
const stamp = path.join(base, ".token-refreshed");
const last = fs.existsSync(stamp) ? Number(fs.readFileSync(stamp, "utf8")) : 0;

if (!flag("force") && Date.now() - last < 7 * 86400000) {
    console.log("토큰 갱신 생략 (최근 7일 내 갱신)");
    process.exit(0);
}

const { token, expiresIn } = await refreshToken();
const envFile = path.join(ROOT, ".env");
const cur = fs.readFileSync(envFile, "utf8");
const re = /^IG_ACCESS_TOKEN=.*$/m;
const next = re.test(cur) ? cur.replace(re, `IG_ACCESS_TOKEN=${token}`) : `${cur.trimEnd()}\nIG_ACCESS_TOKEN=${token}\n`;
fs.writeFileSync(envFile, next, { mode: 0o600 });
fs.writeFileSync(stamp, String(Date.now()));
console.log(`토큰 갱신 완료 — 약 ${Math.round(expiresIn / 86400)}일 유효`);
