/**
 * Windows 작업 스케줄러 연동 릴스 슬롯 감시·텔레그램 알림기 (Orca 종료/재시작 대비 안전망).
 *
 * 매일 11:55 / 16:55 / 20:55 실행:
 *   1) 최근 70분 내 텔레그램 전달 완료 기록(n*_reel.delivered.json / n*.delivered.json)이 있으면 조용히 종료.
 *   2) 전달 기록이 없으면(Orca 앱 종료·재시작·미실행 등) headlines.py로 최신 안전 헤드라인을 수집해
 *      텔레그램(@star_pochak_auto_bot)으로 즉시 알림 + 최신 이슈 TOP 5를 전송한다.
 *
 * Usage:
 *   node scripts/slot-watch.mjs [--dry-run] [--force] [--window-min 70]
 */
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { loadBrand } from "../lib/brand.mjs";
import { ROOT, arg, dataRoot, flag, need, resolvePythonBin } from "../lib/env.mjs";

const BRAND = loadBrand();
const PUB = BRAND.publishing || {};
const DISPLAY = BRAND.display_name || "엔터 포착";
const BASE = dataRoot();
const TZ_OFFSET_MS = (PUB.timezone_offset_hours ?? 9) * 3600e3;
const PYTHON_BIN = resolvePythonBin();
const WINDOW_MIN = Number(arg("window-min") || 70);
const DRY = flag("dry-run");
const FORCE = flag("force");

const nowKst = () => new Date(Date.now() + TZ_OFFSET_MS);
const localDay = () => nowKst().toISOString().slice(0, 10);
const localHHMM = () => nowKst().toISOString().slice(11, 16);

function currentSlotLabel() {
    const h = nowKst().getUTCHours();
    if (h < 14) return "1차 점심 (11:45)";
    if (h < 19) return "2차 오후 (16:45)";
    return "3차 밤 골든타임 (20:45)";
}

function recentDeliveryInfo() {
    const dir = path.join(BASE, localDay());
    if (!fs.existsSync(dir)) return null;
    const cutoff = Date.now() - WINDOW_MIN * 60 * 1000;
    for (const f of fs.readdirSync(dir)) {
        if (!/^n\d+(?:_reel)?\.(delivered|posted)\.json$/.test(f)) continue;
        try {
            const j = JSON.parse(fs.readFileSync(path.join(dir, f), "utf8"));
            const t = Date.parse(j.at || 0);
            if (t >= cutoff) return { file: f, at: j.at };
        } catch {
            // ignore corrupt file
        }
    }
    return null;
}

function refreshAndPickHeadlines(limit = 5) {
    try {
        execFileSync(PYTHON_BIN, [path.join(ROOT, "scripts", "headlines.py")], {
            cwd: ROOT,
            stdio: "ignore",
            timeout: 45000,
        });
    } catch {
        // fallback to existing headlines.json if network/script hiccups
    }
    const hPath = path.join(BASE, localDay(), "headlines.json");
    if (!fs.existsSync(hPath)) return [];
    try {
        const raw = JSON.parse(fs.readFileSync(hPath, "utf8"));
        const items = Array.isArray(raw) ? raw : raw.items || raw.headlines || [];
        const guard = BRAND.copyright_guard || {};
        const blocked = [
            ...(guard.blocked_media || []),
            ...(guard.high_risk_subjects || []),
        ].map((s) => s.toLowerCase());

        const picked = [];
        const seen = new Set();
        for (const it of items) {
            const title = String(it.title || "").trim();
            if (!title || title.startsWith("[사진]") || seen.has(title)) continue;
            const hay = `${title} ${it.url || it.link || ""}`.toLowerCase();
            if (blocked.some((b) => b && hay.includes(b))) continue;
            seen.add(title);
            picked.push(title);
            if (picked.length >= limit) break;
        }
        return picked;
    } catch {
        return [];
    }
}

async function sendTelegram(text) {
    const token = need("TELEGRAM_BOT_TOKEN");
    const chatId = need("TELEGRAM_CHAT_ID");
    const res = await fetch(`https://api.telegram.org/bot${token}/sendMessage`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ chat_id: chatId, text }),
        signal: AbortSignal.timeout(20000),
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.ok) {
        throw new Error(`Telegram sendMessage 실패 (${res.status}): ${data.description || "unknown"}`);
    }
}

const recent = recentDeliveryInfo();
if (recent && !FORCE) {
    console.log(`[slot-watch] ${localHHMM()} 최근 ${WINDOW_MIN}분 내 전달 완료(${recent.file}) — 알림 생략`);
    process.exit(0);
}

const slot = currentSlotLabel();
const tops = refreshAndPickHeadlines(5);
const lines = [
    `⏰ [${DISPLAY} ${slot} 릴스 슬롯 알림]`,
    `현재 시각(${localHHMM()}) 기준 이번 슬롯 릴스가 아직 텔레그램으로 전달되지 않았습니다.`,
    `(PC/Orca 앱 종료 또는 자동화 대기 상태 확인 필요)`,
    ``,
    `🔥 방금 수집한 저작권 안전 최신 이슈 TOP ${tops.length}:`,
    ...(tops.length ? tops.map((t, i) => `${i + 1}. ${t}`) : [`(헤드라인 수집 실패 — 네트워크 상태를 확인해 주세요)`]),
    ``,
    `👉 Orca를 열어 "지금 슬롯 릴스 만들어줘"라고 보내시면 바로 9:16 릴스 제작 후 텔레그램으로 전달됩니다!`,
];
const msg = lines.join("\n");

if (DRY) {
    console.log("=== DRY-RUN TELEGRAM MESSAGE ===");
    console.log(msg);
    process.exit(0);
}

await sendTelegram(msg);
console.log(`[slot-watch] ${localHHMM()} 미전달 알림 텔레그램 전송 완료 (이슈 ${tops.length}건 포함)`);
