/**
 * 인스타그램 카드뉴스·릴스·스토리 API 자동 게시기 (텔레그램 10분 보류 + 쿨다운 가드 + R2 호스팅).
 *
 * 주요 기능:
 *   --check                        토큰·계정 연결 확인
 *   --gap                          발행 간격 및 일일/시간대 상한 확인
 *   --reel-slot                    릴스 발행 가능 슬롯 확인
 *   --dir <폴더> --n <번호> --dry-run   업로드·게시 없이 파일·캡션 점검만
 *   --dir <폴더> --n <번호> --preview   텔레그램 미리보기 전송 + 대기 후 자동 게시
 *   --dir <폴더> --n <번호> --preview --reel-only  릴스 전용 미리보기 등록
 *   --dir <폴더> --n <번호> --deliver [--music "..."]  모바일 수동 업로드용 텔레그램 전달 (음원 추가용, 자동 게시 안 함)
 *   --dir <폴더> --n <번호> --deliver --reel-only [--music "..."]  릴스 모바일 수동 업로드용 전달
 *   --dir <폴더> --n <번호> --reel       릴스 즉시 자동 게시 — 안전 잠금(caption_lint FAIL·금지어·하루 한도·발행 간격) 통과 시에만 게시
 *   --dir <폴더> --n <번호> --reel --reel-gate-only  게시 없이 안전 잠금만 검사 (테스트용)
 *   --due                          대기건 자동 게시 (텔레그램 '보류' 시 중단)
 *   --stories [--dry-run]          최근 게시 카드뉴스 표지 9:16 스토리 자동 게시
 */
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { loadBrand } from "../lib/brand.mjs";
import { ROOT, arg, dataRoot, flag, need, redactSecrets, requirePositiveInt, resolvePythonBin, resolveSafePath } from "../lib/env.mjs";
import { me, publishImages, publishReel, publishStory, publishingQuota } from "../lib/instagram.mjs";

const BRAND = loadBrand();
const PUB = BRAND.publishing;
const DISPLAY = BRAND.display_name;
const R2_PREFIX = (BRAND.r2_prefix || "cardnews").replace(/^\/+|\/+$/g, "");
const BASE = dataRoot();
fs.mkdirSync(BASE, { recursive: true });

const TZ_OFFSET_MS = (PUB.timezone_offset_hours ?? 9) * 3600e3;
const WAIT_MS = (PUB.wait_minutes ?? 10) * 60 * 1000;
const DAILY_MAX = PUB.daily_max ?? 16;
const CARD_GAP_MIN = PUB.card_gap_min ?? 60;
const FEED_RESERVE = PUB.feed_quota_reserve ?? 30;
const STORY_EVERY_MS = (PUB.story_every_hours ?? 4) * 3600e3;
const STORY_MAX = PUB.story_max_per_batch ?? 3;
const MAX_HASHTAGS = PUB.max_hashtags ?? 5;
const REEL_MAX_PER_DAY = 5;
const REEL_EVERY_MS = 120 * 60e3;
const PYTHON_BIN = resolvePythonBin();
// 중복 방지·일일 한도 이력(저장소에 커밋되어 클라우드 실행 사이에도 유지됨). 테스트에서는 환경변수로 경로를 바꾼다.
const HISTORY_FILE = process.env.DELIVERED_HISTORY_FILE?.trim() || path.join(ROOT, "state", "delivered_history.json");

const localDay = (daysAgo = 0) => new Date(Date.now() + TZ_OFFSET_MS - daysAgo * 86400e3).toISOString().slice(0, 10);
const localHour = () => new Date(Date.now() + TZ_OFFSET_MS).getUTCHours();

const tgToken = () => need("TELEGRAM_BOT_TOKEN");
const tgChat = () => need("TELEGRAM_CHAT_ID");
const allowedHoldUsers = () =>
    (process.env.TELEGRAM_ALLOWED_USER_IDS || "")
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);

async function tg(method, body) {
    const opts = body instanceof FormData
        ? { method: "POST", body, signal: AbortSignal.timeout(30000) }
        : {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(body),
            signal: AbortSignal.timeout(20000),
        };
    return fetch(`https://api.telegram.org/bot${tgToken()}/${method}`, opts);
}

if (flag("check")) {
    console.log(await me());
    process.exit(0);
}

// ── 인스타 레이트 리밋 쿨다운 가드 (지수 백오프: 1 → 2 → 4시간) ──
const COOL_FILE = path.join(BASE, "ig_cooldown.json");

function coolLeftMin() {
    if (!fs.existsSync(COOL_FILE)) return 0;
    const c = JSON.parse(fs.readFileSync(COOL_FILE, "utf8"));
    return Math.max(0, Math.ceil((Date.parse(c.until) - Date.now()) / 60000));
}

function exitIfCooling(what) {
    const m = coolLeftMin();
    if (m > 0) {
        console.log(`${what}: 인스타 제한으로 쉬는 중 — ${m}분 남음 (ig_cooldown.json)`);
        process.exit(0);
    }
}

async function guardIG(what, fn) {
    try {
        const r = await fn();
        if (fs.existsSync(COOL_FILE)) {
            const c = JSON.parse(fs.readFileSync(COOL_FILE, "utf8"));
            if (c.strikes) fs.writeFileSync(COOL_FILE, JSON.stringify({ ...c, strikes: 0 }, null, 1));
        }
        return r;
    } catch (e) {
        const msg = redactSecrets(e.message || e);
        if (/too many actions|rate limit|request limit|limit reached|publishing limit|spam/i.test(msg)) {
            const prev = fs.existsSync(COOL_FILE) ? JSON.parse(fs.readFileSync(COOL_FILE, "utf8")) : {};
            const strikes = Math.min((prev.strikes || 0) + 1, 3);
            const mins = 60 * 2 ** (strikes - 1);
            const until = new Date(Date.now() + mins * 60e3).toISOString();
            fs.writeFileSync(COOL_FILE, JSON.stringify({ until, strikes, reason: msg.slice(0, 200), what }, null, 1));
            await tg("sendMessage", { chat_id: tgChat(), text: `⏳ ${DISPLAY} 인스타 제한(${what}) — ${mins}분 쉬고 다시 시도해요` }).catch(() => {});
            console.log(`${what}: 인스타 제한 — ${mins}분 쉼 (${msg.slice(0, 120)})`);
            process.exit(0);
        }
        throw new Error(msg);
    }
}

async function exitIfNoQuota(what, min = 1) {
    const q = await publishingQuota();
    if (q && q.total - q.used < min) {
        console.log(`${what}: 24시간 게시 한도 ${q.used}/${q.total} — 이번엔 건너뜀`);
        process.exit(0);
    }
    return q;
}

/**
 * 텔레그램 '보류 / hold / stop' 메시지 확인 (chat_id + 선택적 user_id 화이트리스트 검증).
 */
async function heldOnTelegram(sinceMs) {
    const payload = await (await tg("getUpdates", { limit: 100 })).json().catch(() => ({}));
    const chat = String(tgChat());
    const whitelist = allowedHoldUsers();
    return (payload.result || []).some(({ message: m }) => {
        if (!m || String(m.chat?.id) !== chat) return false;
        if (whitelist.length && !whitelist.includes(String(m.from?.id || ""))) return false;
        return m.date * 1000 >= sinceMs && /보류|stop|hold/i.test(m.text || "");
    });
}

/**
 * Cloudflare R2 공개 업로드 (보안: 로컬 설치 wrangler 사용, 키 경로 탈출 차단, https 검증).
 */
function putR2(key, localFile, type = "image/jpeg") {
    if (key.includes("..") || key.startsWith("/")) {
        throw new Error(`안전하지 않은 R2 오브젝트 키입니다: ${key}`);
    }
    const baseUrl = need("R2_PUBLIC_BASE").replace(/\/+$/, "");
    if (!baseUrl.startsWith("https://")) {
        throw new Error("R2_PUBLIC_BASE는 반드시 https:// URL이어야 합니다.");
    }
    const wranglerBin = process.env.WRANGLER_BIN?.trim() || "wrangler";
    const r2Args = ["r2", "object", "put", `${need("R2_BUCKET")}/${key}`, "--file", localFile, "--content-type", type, "--remote"];
    const winWranglerJs = process.platform === "win32" && process.env.APPDATA
        ? path.join(process.env.APPDATA, "npm", "node_modules", "wrangler", "bin", "wrangler.js")
        : "";
    if (process.platform === "win32" && wranglerBin === "wrangler" && winWranglerJs && fs.existsSync(winWranglerJs)) {
        execFileSync(process.execPath, [winWranglerJs, ...r2Args], { stdio: "ignore", timeout: 120000 });
    } else {
        execFileSync(wranglerBin, r2Args, { stdio: "ignore", timeout: 120000 });
    }
    return `${baseUrl}/${key}`;
}

async function putPublic(key, localFile, type = "image/jpeg") {
    const url = putR2(key, localFile, type);
    const head = await fetch(url, { method: "HEAD", signal: AbortSignal.timeout(15000) });
    if (!head.ok) throw new Error(`R2 공개 URL 확인 실패 (${head.status}): ${path.basename(localFile)}`);
    return url;
}

function cardFiles(dirPath, num) {
    const pages = fs.readdirSync(dirPath)
        .filter((f) => new RegExp(`^n${num}_p\\d+\\.jpg$`).test(f))
        .sort((a, b) => Number(a.match(/_p(\d+)/)[1]) - Number(b.match(/_p(\d+)/)[1]));
    if (!pages.length && fs.existsSync(path.join(dirPath, `n${num}_points.jpg`))) {
        pages.push(`n${num}_points.jpg`);
    }
    return [`n${num}_feed.jpg`, ...pages].map((f) => path.join(dirPath, f)).filter((f) => fs.existsSync(f));
}

function deliverMediaFiles(dirPath, num) {
    const pages = fs.readdirSync(dirPath)
        .filter((f) => new RegExp(`^n${num}_p\\d+\\.(jpg|mp4)$`, "i").test(f))
        .sort((a, b) => Number(a.match(/_p(\d+)/)[1]) - Number(b.match(/_p(\d+)/)[1]));
    if (!pages.length && fs.existsSync(path.join(dirPath, `n${num}_points.jpg`))) {
        pages.push(`n${num}_points.jpg`);
    }
    return [`n${num}_feed.jpg`, ...pages].map((f) => path.join(dirPath, f)).filter((f) => fs.existsSync(f));
}

function prepareTelegramPhoto(localFile) {
    if (localFile.toLowerCase().endsWith(".mp4")) return localFile;
    const tmpDir = path.join(BASE, "_tg_tmp");
    fs.mkdirSync(tmpDir, { recursive: true });
    const out = path.join(tmpDir, path.basename(localFile));
    // 텔레그램 안드로이드는 높이/너비 > 1280px 사진에 대해 'y(_121)'와 'w(_119)' 두 버전을
    // 모두 생성·자동저장해 갤러리 중복이 발생하므로, 전달용 복사본만 정확히 4:5(1024x1280) 이하로 맞춤
    const pyCode = [
        "import sys",
        "from PIL import Image",
        "im = Image.open(sys.argv[1]).convert('RGB')",
        "w, h = im.size",
        "m = max(w, h)",
        "if m > 1280:",
        "    s = 1280 / m",
        "    im = im.resize((int(round(w * s)), int(round(h * s))), Image.LANCZOS)",
        "im.save(sys.argv[2], format='JPEG', quality=95)",
    ].join("\n");
    execFileSync(PYTHON_BIN, ["-c", pyCode, localFile, out], { stdio: "ignore", timeout: 30000 });
    return out;
}

const sleepMs = (ms) => new Promise((r) => setTimeout(r, ms));

async function tgChecked(method, body) {
    const res = await tg(method, body);
    const data = await res.json().catch(() => ({}));
    if (!res.ok || !data.ok) {
        throw new Error(`Telegram ${method} 실패 (${res.status}): ${data.description || "unknown"}`);
    }
    return data;
}

const capByNow = () => {
    const h = localHour();
    return h < 12 ? Math.ceil(DAILY_MAX * 0.25) : h < 15 ? Math.ceil(DAILY_MAX * 0.5) : h < 18 ? Math.ceil(DAILY_MAX * 0.75) : DAILY_MAX;
};
const reelCapByNow = () => {
    const h = localHour();
    return h < 13 ? 2 : h < 17 ? 3 : REEL_MAX_PER_DAY;
};

function todayCount() {
    const d = path.join(BASE, localDay(0));
    if (!fs.existsSync(d)) return 0;
    const keys = new Set();
    for (const f of fs.readdirSync(d)) {
        const m = f.match(/^(n\d+(?:_reel)?)\.(posted|pending|delivered)\.json$/);
        if (!m) continue;
        if (m[2] === "pending" && fs.existsSync(path.join(d, `${m[1]}.HOLD`))) continue;
        keys.add(m[1]);
    }
    return keys.size;
}

function historyEntries() {
    if (!fs.existsSync(HISTORY_FILE)) return [];
    try {
        const j = JSON.parse(fs.readFileSync(HISTORY_FILE, "utf8"));
        return Array.isArray(j) ? j : [];
    } catch {
        return [];
    }
}

/**
 * 릴스 자동 게시 안전 잠금(하드 스톱) — 업로드·Instagram Graph API 호출 전에 검사한다.
 * ① caption_lint.py FAIL (논란·사생활 금지어, 뉴스 요약문 훅, 저작권 주의 매체, 고위험 인물, 해시태그 등)
 * ② 훅·캡션에 topic_policy.blocklist 금지어 포함
 * ③ 하루 게시 한도(publishing.daily_max) 이상
 * ④ 마지막 게시·전달 뒤 최소 간격(publishing.card_gap_min) 미달
 * 하나라도 걸리면 종료 코드 1로 즉시 멈춘다(게시 안 함).
 */
function assertReelPublishAllowed(num, capPath, hookPath) {
    try {
        execFileSync(PYTHON_BIN, [path.join(ROOT, "scripts", "caption_lint.py"), capPath], { stdio: "inherit" });
    } catch {
        console.error(`⛔ 자동 게시 차단: caption_lint FAIL — n${num} 캡션이 기준을 통과하지 못해 인스타에 올리지 않았어요.`);
        process.exit(1);
    }
    const hookText = fs.existsSync(hookPath) ? fs.readFileSync(hookPath, "utf8").trim() : "";
    const checked = `${fs.readFileSync(capPath, "utf8")}\n${hookText}`;
    const blocked = [...new Set((BRAND.topic_policy?.blocklist || []).filter((w) => w && checked.includes(w)))];
    if (blocked.length) {
        console.error(`⛔ 자동 게시 차단: 논란·사생활 금지어(${blocked.join(", ")}) 포함 — n${num}을 인스타에 올리지 않았어요.`);
        process.exit(1);
    }
    const today = localDay(0);
    const hist = historyEntries();
    const histToday = hist.filter((h) => h.date === today || String(h.delivered_at || "").slice(0, 10) === today).length;
    const postedToday = Math.max(todayCount(), histToday);
    if (postedToday >= DAILY_MAX) {
        console.error(`⛔ 자동 게시 차단: 오늘 ${postedToday}건(하루 최대 ${DAILY_MAX}건) — 하루 한도`);
        process.exit(1);
    }
    let last = 0;
    for (const k of [0, 1]) {
        const dd = path.join(BASE, localDay(k));
        if (!fs.existsSync(dd)) continue;
        for (const f of fs.readdirSync(dd).filter((x) => /^n\d+(?:_reel)?\.(posted|pending|delivered)\.json$/.test(x))) {
            if (f.includes("pending") && fs.existsSync(path.join(dd, f.replace("pending.json", "HOLD")))) continue;
            try {
                const j = JSON.parse(fs.readFileSync(path.join(dd, f), "utf8"));
                last = Math.max(last, Date.parse(j.at) || 0);
            } catch {
                // 기록 파일을 읽을 수 없으면 건너뜀 (다른 기록으로 판단)
            }
        }
    }
    for (const h of hist.slice(-10)) {
        const t = Date.parse(h.delivered_at || "");
        if (Number.isFinite(t)) last = Math.max(last, t);
    }
    if (last) {
        const mins = Math.floor((Date.now() - last) / 60000);
        if (mins < CARD_GAP_MIN) {
            console.error(`⛔ 자동 게시 차단: 마지막 게시 뒤 ${mins}분(최소 ${CARD_GAP_MIN}분 간격 필요) — 간격 미달`);
            process.exit(1);
        }
    }
}

function hookOf(dirPath, num) {
    const hookFile = path.join(dirPath, `n${num}_hook.txt`);
    const capFile = path.join(dirPath, `n${num}_caption.txt`);
    const hook = fs.existsSync(hookFile)
        ? fs.readFileSync(hookFile, "utf8").trim()
        : fs.existsSync(capFile)
            ? fs.readFileSync(capFile, "utf8").split("\n")[0].trim()
            : "";
    return hook.length > 34 ? `${hook.slice(0, 33)}…` : hook;
}

// ── 1) 발행 간격·한도 조회 (--gap) ──
if (flag("gap")) {
    let last = 0;
    for (const k of [0, 1]) {
        const d = path.join(BASE, localDay(k));
        if (!fs.existsSync(d)) continue;
        for (const f of fs.readdirSync(d).filter((x) => /^n\d+\.(posted|pending|delivered)\.json$/.test(x))) {
            const j = JSON.parse(fs.readFileSync(path.join(d, f), "utf8"));
            if (f.includes("pending") && fs.existsSync(path.join(d, f.replace("pending.json", "HOLD")))) continue;
            last = Math.max(last, Date.parse(j.at));
        }
    }
    const n = todayCount();
    const mins = last ? Math.floor((Date.now() - last) / 60000) : null;
    const tail = mins == null ? "오늘·어제 게시 없음" : `마지막 게시·대기 뒤 ${mins}분`;
    if (n >= DAILY_MAX) console.log(`하루한도 — 오늘 ${n}건(최대 ${DAILY_MAX}) · ${tail}`);
    else if (n >= capByNow()) console.log(`시간대한도 — 지금까지 ${n}건(${localHour()}시까지 ${capByNow()}건) · ${tail}`);
    else if (mins != null && mins < CARD_GAP_MIN) console.log(`간격대기 — ${tail}(${CARD_GAP_MIN}분 필요) · 오늘 ${n}/${DAILY_MAX}건`);
    else console.log(`카드가능 — ${tail} · 오늘 ${n}/${DAILY_MAX}건`);
    process.exit(0);
}

// ── 2) 스토리 묶음 자동 게시 (--stories) ──
if (flag("stories")) {
    if (fs.existsSync(path.join(BASE, "stories.PAUSE"))) {
        console.log("스토리: 일시 중지 (stories.PAUSE)");
        process.exit(0);
    }
    const stateFile = path.join(BASE, "stories_state.json");
    const state = fs.existsSync(stateFile) ? JSON.parse(fs.readFileSync(stateFile, "utf8")) : { last_at: null, done: {} };
    const hour = localHour();
    const since = state.last_at ? Date.now() - Date.parse(state.last_at) : Infinity;
    if ((hour < 8 || hour > 23) && !flag("dry-run")) { console.log("스토리: 08~23시만"); process.exit(0); }
    if (since < STORY_EVERY_MS && !flag("force") && !flag("dry-run")) {
        console.log(`스토리: 다음 묶음까지 ${Math.ceil((STORY_EVERY_MS - since) / 60000)}분`);
        process.exit(0);
    }
    const posts = [];
    for (const day of [localDay(1), localDay(0)]) {
        const d = path.join(BASE, day);
        if (!fs.existsSync(d)) continue;
        for (const f of fs.readdirSync(d).filter((x) => /^n\d+\.posted\.json$/.test(x))) {
            const num = f.match(/^n(\d+)/)[1];
            const key = `${day}/n${num}`;
            const posted = JSON.parse(fs.readFileSync(path.join(d, f), "utf8"));
            if (state.done[key] || Date.now() - Date.parse(posted.at) > 20 * 3600e3) continue;
            posts.push({ key, day, d, num, at: posted.at, files: cardFiles(d, num).slice(0, 1) });
        }
    }
    if (!posts.length) { console.log("스토리: 새로 게시된 카드뉴스 없음"); process.exit(0); }
    exitIfCooling("스토리");
    const q = flag("dry-run") ? null : await publishingQuota();
    const budget = q ? Math.min(STORY_MAX, q.total - q.used - FEED_RESERVE) : STORY_MAX;
    if (budget <= 0) { console.log(`스토리: 게시 한도 ${q.used}/${q.total} — 피드 몫 ${FEED_RESERVE}건 보존`); process.exit(0); }

    posts.sort((a, b) => Date.parse(b.at) - Date.parse(a.at));
    const pick = [];
    let total = 0;
    for (const p of posts) {
        if (total + p.files.length > budget) {
            if (!pick.length) { p.files = p.files.slice(0, budget); pick.push(p); }
            break;
        }
        pick.push(p);
        total += p.files.length;
    }
    const skipped = posts.filter((p) => !pick.includes(p));
    pick.reverse();

    const tmp = path.join(BASE, "_stories");
    fs.mkdirSync(tmp, { recursive: true });
    const frames = [];
    for (const p of pick) {
        p.files.forEach((src, i) => {
            const out = path.join(tmp, `${p.day}_n${p.num}_s${i + 1}.jpg`);
            const hook = hookOf(p.d, p.num);
            const args = [path.join(ROOT, "scripts", "story_frame.py"), src, out, "--page", `${i + 1}/${p.files.length}`];
            if (i === 0 && hook) args.push("--hook", hook);
            execFileSync(PYTHON_BIN, args, { stdio: "ignore" });
            frames.push({ p, out });
        });
    }
    console.log(`스토리 ${frames.length}장: ${pick.map((p) => `${p.key}(${p.files.length})`).join(", ")}`);
    if (flag("dry-run")) process.exit(0);

    for (const p of skipped) state.done[p.key] = `skipped ${new Date().toISOString()}`;
    state.last_at = new Date().toISOString();
    const save = () => fs.writeFileSync(stateFile, JSON.stringify(state, null, 1));
    save();

    let ok = 0;
    for (const { p, out } of frames) {
        const url = await putPublic(`${R2_PREFIX}/stories/${path.basename(out)}`, out);
        if (!String(state.done[p.key] || "").startsWith("20")) { state.done[p.key] = `partial ${new Date().toISOString()}`; save(); }
        await guardIG("스토리", () => publishStory({ imageUrl: url }));
        ok += 1;
        if (out === frames.filter((f) => f.p === p).at(-1).out) state.done[p.key] = new Date().toISOString();
        save();
    }
    await tg("sendMessage", { chat_id: tgChat(), text: `📲 ${DISPLAY} 스토리 ${ok}장 게시 (${pick.map((p) => p.key).join(", ")})` }).catch(() => {});
    console.log(`스토리 게시 완료 ${ok}장`);
    process.exit(0);
}

// ── 3) 릴스 슬롯 조회 (--reel-slot) ──
if (flag("reel-slot")) {
    const stateFile = path.join(BASE, "reels_state.json");
    const state = fs.existsSync(stateFile) ? JSON.parse(fs.readFileSync(stateFile, "utf8")) : { last_at: null, done: {} };
    const hour = localHour();
    const today = Object.values(state.done)
        .map((v) => String(v).match(/\d{4}-\d\d-\d\dT[\d:.]+Z/)?.[0])
        .filter(Boolean)
        .filter((t) => new Date(Date.parse(t) + TZ_OFFSET_MS).toISOString().slice(0, 10) === localDay(0)).length;
    const since = state.last_at ? Date.now() - Date.parse(state.last_at) : Infinity;
    if (hour < 8 || hour > 23) console.log("릴스불가 — 08~23시만");
    else if (todayCount() >= DAILY_MAX) console.log(`릴스불가 — 하루한도 ${DAILY_MAX}건`);
    else if (today >= REEL_MAX_PER_DAY) console.log(`릴스불가 — 오늘 ${today}개(최대 ${REEL_MAX_PER_DAY})`);
    else if (today >= reelCapByNow()) console.log(`릴스불가 — 시간대한도(${hour}시까지 ${reelCapByNow()}개)`);
    else if (since < REEL_EVERY_MS) console.log(`릴스불가 — 직전 릴스 뒤 ${Math.floor(since / 60000)}분(${REEL_EVERY_MS / 60000}분 필요)`);
    else console.log(`릴스가능 — 오늘 ${today}개`);
    process.exit(0);
}

// ── 4) 릴스 게시 (--reel) ──
if (flag("reel")) {
    const d = resolveSafePath(arg("dir"), ROOT);
    const num = requirePositiveInt(String(arg("n") || "").replace(/^n/, ""), "n");
    const f = (x) => path.join(d, x);
    if (fs.existsSync(f(`n${num}_reel.HOLD`))) { console.log(`보류: n${num}_reel.HOLD`); process.exit(0); }
    if (fs.existsSync(f(`n${num}_reel.posted.json`))) { console.log("릴스 이미 게시됨"); process.exit(0); }
    if (fs.existsSync(f(`n${num}.posted.json`)) || fs.existsSync(f(`n${num}.pending.json`))) {
        console.log(`릴스 거부: n${num}은 카드뉴스로 이미 올렸거나 대기 중`);
        process.exit(0);
    }
    const capPath = f(`n${num}_caption.txt`);
    if (!fs.existsSync(capPath)) throw new Error(`캡션 파일이 없습니다: n${num}_caption.txt`);
    assertReelPublishAllowed(num, capPath, f(`n${num}_hook.txt`));
    if (flag("reel-gate-only")) { console.log("릴스 게시 안전 잠금 통과"); process.exit(0); }
    if (!fs.existsSync(f(`n${num}_reel.mp4`)) || fs.statSync(f(`n${num}_reel.mp4`)).size === 0) {
        throw new Error(`릴스 영상이 없습니다: n${num}_reel.mp4`);
    }
    const caption = fs.readFileSync(capPath, "utf8").trim();
    const url = await putPublic(`${R2_PREFIX}/${path.basename(d)}/n${num}/n${num}_reel.mp4`, f(`n${num}_reel.mp4`), "video/mp4");
    exitIfCooling("릴스");
    await exitIfNoQuota("릴스");
    let coverUrl = null;
    const coverPath = f(`n${num}_feed.jpg`);
    if (fs.existsSync(coverPath)) {
        try {
            coverUrl = await putPublic(`${R2_PREFIX}/${path.basename(d)}/n${num}/n${num}_feed.jpg`, coverPath, "image/jpeg");
        } catch (err) {
            console.warn(`릴스 커버 업로드 실패 — cover_url 없이 게시 계속: ${redactSecrets(err?.message || err)}`);
        }
    }
    const result = await guardIG("릴스", () => publishReel({ videoUrl: url, caption, coverUrl, shareToFeed: true }));
    fs.writeFileSync(f(`n${num}_reel.posted.json`), JSON.stringify({ ...result, ...(coverUrl ? { coverUrl } : {}), at: new Date().toISOString() }, null, 2));
    const stateFile = path.join(BASE, "reels_state.json");
    const state = fs.existsSync(stateFile) ? JSON.parse(fs.readFileSync(stateFile, "utf8")) : { last_at: null, done: {} };
    state.done[`${path.basename(d)}/n${num}`] = new Date().toISOString();
    state.last_at = state.last_at && Date.parse(state.last_at) > Date.now() - 3600e3 ? state.last_at : new Date().toISOString();
    fs.writeFileSync(stateFile, JSON.stringify(state, null, 1));
    // 게시 직후 텔레그램 확인 알림: 영상 사본 + 캡션 + 게시 링크 (문제가 있으면 인스타 앱에서 바로 삭제할 수 있게).
    // 알림 전송이 실패해도 이미 게시된 릴스에는 영향이 없게 조용히 넘긴다.
    try {
        const copyForm = new FormData();
        copyForm.set("chat_id", tgChat());
        copyForm.set("video", new Blob([fs.readFileSync(f(`n${num}_reel.mp4`))], { type: "video/mp4" }), `n${num}_reel.mp4`);
        await tgChecked("sendVideo", copyForm);
        await sleepMs(1100);
        await tgChecked("sendMessage", { chat_id: tgChat(), text: caption.slice(0, 4000) });
    } catch (err) {
        console.warn(`게시 후 텔레그램 사본 전송 실패(게시는 완료됨): ${redactSecrets(err?.message || err)}`);
    }
    await tg("sendMessage", {
        chat_id: tgChat(),
        text: `🎬 ${DISPLAY} 릴스 자동 게시 완료 (n${num})\n${result.permalink}\n위 영상·캡션은 확인용 사본이에요. 문제가 있으면 인스타 앱에서 바로 삭제하면 돼요.`,
    }).catch(() => {});
    console.log(`릴스 게시 완료: ${result.permalink}`);
    process.exit(0);
}

// ── 5) 대기건 자동 게시 (--due) ──
if (flag("due")) {
    for (const day of [localDay(0), localDay(1)]) {
        const dd = path.join(BASE, day);
        if (!fs.existsSync(dd)) continue;
        for (const h of fs.readdirSync(dd).filter((x) => x.endsWith(".HOLD"))) {
            const m = fs.readFileSync(path.join(dd, h), "utf8").match(/release_at=(\S+)/);
            if (!m || Date.now() < Date.parse(m[1])) continue;
            const bk = path.join(ROOT, "backups", "hold-released", day);
            fs.mkdirSync(bk, { recursive: true });
            fs.copyFileSync(path.join(dd, h), path.join(bk, h));
            fs.unlinkSync(path.join(dd, h));
            const pend = path.join(dd, h.replace(/\.HOLD$/, ".pending.json"));
            if (fs.existsSync(pend)) {
                const cur = JSON.parse(fs.readFileSync(pend, "utf8"));
                fs.writeFileSync(pend, JSON.stringify({ ...cur, at: new Date(Date.now() - WAIT_MS - 1000).toISOString(), released: m[1] }));
            }
            console.log(`예약 해제: ${day} ${h}`);
        }
    }
    exitIfCooling("게시");
    let published = false;
    let any = false;
    for (const day of [localDay(0), localDay(1)]) {
        const d = path.join(BASE, day);
        if (!fs.existsSync(d)) continue;
        for (const f of fs.readdirSync(d).filter((x) => /^n\d+\.pending\.json$/.test(x)).sort()) {
            const num = f.match(/^n(\d+)/)[1];
            if (fs.existsSync(path.join(d, `n${num}.posted.json`)) || fs.existsSync(path.join(d, `n${num}.HOLD`))) continue;
            any = true;
            const since = Date.parse(JSON.parse(fs.readFileSync(path.join(d, f), "utf8")).at);
            if (await heldOnTelegram(since)) {
                fs.writeFileSync(path.join(d, `n${num}.HOLD`), `held via telegram ${new Date().toISOString()}\n`);
                await tg("sendMessage", { chat_id: tgChat(), text: `⏸ ${DISPLAY} ${day} n${num} 보류 — 게시하지 않았어요` }).catch(() => {});
                console.log(`${day} n${num}: 보류`);
                continue;
            }
            if (Date.now() - since < WAIT_MS) {
                console.log(`${day} n${num}: 대기 중 (${Math.ceil((WAIT_MS - (Date.now() - since)) / 60000)}분 남음)`);
                continue;
            }
            if (published) { console.log(`${day} n${num}: 이번 실행은 1건만`); continue; }
            execFileSync(process.execPath, [process.argv[1], "--dir", d, "--n", num], { stdio: "inherit" });
            published = true;
            exitIfCooling("게시");
        }
    }
    for (const day of [localDay(0), localDay(1)]) {
        const d = path.join(BASE, day);
        if (!fs.existsSync(d)) continue;
        for (const f of fs.readdirSync(d).filter((x) => /^n\d+_reel\.pending\.json$/.test(x))) {
            const num = f.match(/^n(\d+)/)[1];
            if (fs.existsSync(path.join(d, `n${num}_reel.posted.json`)) || fs.existsSync(path.join(d, `n${num}_reel.HOLD`))) continue;
            any = true;
            const since = Date.parse(JSON.parse(fs.readFileSync(path.join(d, f), "utf8")).at);
            if (await heldOnTelegram(since)) {
                fs.writeFileSync(path.join(d, `n${num}_reel.HOLD`), `held via telegram ${new Date().toISOString()}\n`);
                await tg("sendMessage", { chat_id: tgChat(), text: `⏸ ${DISPLAY} ${day} n${num} 릴스 보류` }).catch(() => {});
                console.log(`${day} n${num} 릴스: 보류`);
                continue;
            }
            if (Date.now() - since < WAIT_MS) { console.log(`${day} n${num} 릴스: 대기 중`); continue; }
            if (published) { console.log(`${day} n${num} 릴스: 이번 실행은 1건만`); continue; }
            execFileSync(process.execPath, [process.argv[1], "--reel", "--dir", d, "--n", num], { stdio: "inherit" });
            published = true;
            exitIfCooling("게시");
        }
    }
    if (!any) console.log("게시 대기 없음");
    process.exit(0);
}

// ── 6) 카드뉴스 미리보기 / 즉시 게시 ──
const dir = resolveSafePath(arg("dir"), ROOT);
const n = requirePositiveInt(String(arg("n") || "").replace(/^n/, ""), "n");
if (!fs.existsSync(dir)) throw new Error(`폴더를 찾을 수 없습니다: ${dir}`);
const dry = flag("dry-run");
const file = (name) => path.join(dir, name);

if (fs.existsSync(file(`n${n}.HOLD`))) { console.log(`보류: n${n}.HOLD 있음`); process.exit(0); }
if (fs.existsSync(file(`n${n}.posted.json`))) { console.log("이미 게시됨"); process.exit(0); }

const first = file(`n${n}_feed.jpg`);
if (!fs.existsSync(first)) throw new Error(`1장 정지 이미지 없음: n${n}_feed.jpg`);
const slides = cardFiles(dir, n);
if (slides.length > 10) throw new Error(`슬라이드 ${slides.length}장 — 인스타 최대 10장`);

let caption = fs.readFileSync(file(`n${n}_caption.txt`), "utf8").trim();
const tags = caption.match(/#[^\s#]+/g) || [];
if (tags.length > MAX_HASHTAGS) {
    for (const t of tags.slice(MAX_HASHTAGS)) {
        caption = caption.replace(new RegExp(`\\s*${t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?=\\s|$)`), "");
    }
    console.log(`⚠️ 해시태그 ${tags.length}개 → ${MAX_HASHTAGS}개로 조정`);
}
if (caption.length > 2200) throw new Error(`캡션 ${caption.length}자 — 인스타 최대 2,200자`);

console.log(`슬라이드 ${slides.length}장: ${slides.map((s) => path.basename(s)).join(", ")}`);
console.log(`캡션 ${caption.length}자, 해시태그 ${Math.min(tags.length, MAX_HASHTAGS)}개`);
if (dry) process.exit(0);

if (flag("deliver") && flag("reel-only")) {
    if (fs.existsSync(file(`n${n}_reel.delivered.json`)) && !flag("force")) {
        console.log("이미 텔레그램으로 전달된 릴스입니다 (--force로 재전송 가능)");
        process.exit(0);
    }
    const out = file(`n${n}_reel.mp4`);
    if (!fs.existsSync(out) || fs.statSync(out).size === 0) {
        const hook = hookOf(dir, n);
        execFileSync(PYTHON_BIN, [path.join(ROOT, "scripts", "news_reel.py"), "--out", out, ...(hook ? ["--hook", hook] : []), ...slides], { stdio: "inherit" });
    }
    const musicHint = arg("music") || "영상 원본 음성 유지 또는 트렌딩 잔잔한 BGM(볼륨 10~15%)";
    let vWidth = 1080;
    let vHeight = 1920;
    let vDur = 16;
    try {
        const metaRaw = execFileSync(
            PYTHON_BIN,
            [
                "-c",
                "import sys,subprocess,json; sys.path.insert(0,sys.argv[1]); from brand_config import find_bin; fp=find_bin('ffprobe','FFPROBE_BIN'); r=subprocess.run([fp,'-v','quiet','-print_format','json','-show_streams','-show_format',sys.argv[2]],capture_output=True,text=True); d=json.loads(r.stdout); vs=next((s for s in d.get('streams',[]) if s.get('codec_type')=='video'),{}); print(json.dumps({'w':int(vs.get('width',1080)),'h':int(vs.get('height',1920)),'d':int(round(float(d.get('format',{}).get('duration',16))))}))",
                path.join(ROOT, "scripts"),
                out,
            ],
            { encoding: "utf8", timeout: 15000 }
        ).trim();
        const m = JSON.parse(metaRaw);
        if (m.w) vWidth = m.w;
        if (m.h) vHeight = m.h;
        if (m.d) vDur = m.d;
    } catch {
        // fallback to 1080x1920 16s
    }
    const form = new FormData();
    form.set("chat_id", tgChat());
    form.set("width", String(vWidth));
    form.set("height", String(vHeight));
    form.set("duration", String(vDur));
    form.set("supports_streaming", "true");
    form.set("video", new Blob([fs.readFileSync(out)], { type: "video/mp4" }), path.basename(out));
    await tgChecked("sendVideo", form);
    const coverSrc = file(`n${n}_feed.jpg`);
    let hasCover = false;
    if (fs.existsSync(coverSrc)) {
        await sleepMs(1100);
        const coverSend = prepareTelegramPhoto(coverSrc);
        const cf = new FormData();
        cf.set("chat_id", tgChat());
        cf.set("photo", new Blob([fs.readFileSync(coverSend)], { type: "image/jpeg" }), path.basename(coverSrc));
        await tgChecked("sendPhoto", cf);
        hasCover = true;
    }
    await tgChecked("sendMessage", { chat_id: tgChat(), text: caption.slice(0, 4000) });
    await tgChecked("sendMessage", {
        chat_id: tgChat(),
        text: [
            `📲 [모바일 업로드용 릴스 전달] ${DISPLAY} n${n} (자동 발행 안 함)`,
            `🎵 추천 음원: ${musicHint}`,
            hasCover
                ? `✅ 순서: 위 영상 선택(릴스) → 커버 수정(함께 보낸 표지 이미지) → 음원 추가 → 바로 위 캡션 붙여넣기`
                : `✅ 순서: 위 영상 선택(릴스) → 음원 추가 → 바로 위 캡션 붙여넣기`,
        ].join("\n"),
    });
    fs.writeFileSync(file(`n${n}_reel.delivered.json`), JSON.stringify({ at: new Date().toISOString(), mode: "telegram_deliver_reel", music: musicHint }, null, 2));
    console.log(`릴스 텔레그램 전달 완료 (자동 발행 안 함) — n${n}_reel.delivered.json`);
    process.exit(0);
}

if (flag("deliver")) {
    if (fs.existsSync(file(`n${n}.delivered.json`)) && !flag("force")) {
        console.log("이미 텔레그램으로 전달된 카드뉴스입니다 (--force로 재전송 가능)");
        process.exit(0);
    }
    const mediaList = deliverMediaFiles(dir, n);
    if (!mediaList.length) throw new Error(`전달할 슬라이드 파일이 없습니다: n${n}`);
    if (mediaList.length > 10) throw new Error(`슬라이드 ${mediaList.length}장 — 인스타·텔레그램 앨범 최대 10장`);
    const musicHint = arg("music") || "콘텐츠 분위기에 맞는 인스타 트렌딩 음원";
    // 1장씩 1.1초 간격 순차 전송 + 1280px 이하 정규화:
    // ① 텔레그램 안드로이드 _119/_121 이중 저장(중복) 원천 방지
    // ② 갤러리 저장 시간 순서를 1→2→3→4→5 정확히 고정
    for (let i = 0; i < mediaList.length; i += 1) {
        const src = mediaList[i];
        const isVideo = src.toLowerCase().endsWith(".mp4");
        const sendPath = isVideo ? src : prepareTelegramPhoto(src);
        const form = new FormData();
        form.set("chat_id", tgChat());
        if (isVideo) {
            form.set("video", new Blob([fs.readFileSync(sendPath)], { type: "video/mp4" }), path.basename(src));
            await tgChecked("sendVideo", form);
        } else {
            form.set("photo", new Blob([fs.readFileSync(sendPath)], { type: "image/jpeg" }), path.basename(src));
            await tgChecked("sendPhoto", form);
        }
        if (i < mediaList.length - 1) await sleepMs(1100);
    }
    // 캡션만 단독 메시지로 전송 → 모바일에서 길게 눌러 1탭 복사 후 인스타에 바로 붙여넣기 가능
    await tgChecked("sendMessage", { chat_id: tgChat(), text: caption.slice(0, 4000) });
    await tgChecked("sendMessage", {
        chat_id: tgChat(),
        text: [
            `📲 [모바일 업로드용 전달] ${DISPLAY} n${n} (${mediaList.length}장 · 자동 발행 안 함)`,
            `🎵 추천 음원: ${musicHint}`,
            `✅ 업로드 순서:`,
            `1) 갤러리 최신 ${mediaList.length}장 순서대로 선택 (1→${mediaList.length})`,
            `2) 바로 위 캡션 1탭 복사`,
            `3) 인스타 앱 → 캐러셀(${mediaList.length}장) → 음악 추가 → 캡션 붙여넣기`,
        ].join("\n"),
    });
    fs.writeFileSync(
        file(`n${n}.delivered.json`),
        JSON.stringify({ at: new Date().toISOString(), mode: "telegram_deliver", slides: mediaList.length, music: musicHint }, null, 2)
    );
    console.log(`모바일 업로드용 텔레그램 전달 완료 (${mediaList.length}장 순차·중복방지, 자동 발행 안 함) — n${n}.delivered.json`);
    process.exit(0);
}

if (flag("preview") && flag("reel-only")) {
    if (fs.existsSync(file(`n${n}_reel.pending.json`))) { console.log("이미 릴스 미리보기 대기 중"); process.exit(0); }
    const out = file(`n${n}_reel.mp4`);
    if (!fs.existsSync(out) || fs.statSync(out).size === 0) {
        const hook = hookOf(dir, n);
        execFileSync(PYTHON_BIN, [path.join(ROOT, "scripts", "news_reel.py"), "--out", out, ...(hook ? ["--hook", hook] : []), ...slides], { stdio: "inherit" });
    }
    const form = new FormData();
    form.set("chat_id", tgChat());
    form.set("video", new Blob([fs.readFileSync(out)], { type: "video/mp4" }), path.basename(out));
    form.set("caption", `🎬 ${DISPLAY} n${n} 릴스 미리보기\n${PUB.wait_minutes ?? 10}분 안에 "보류"라고 보내면 올리지 않아요.`);
    await tg("sendVideo", form);
    await tg("sendMessage", { chat_id: tgChat(), text: caption.slice(0, 4000) });
    const now = new Date().toISOString();
    fs.writeFileSync(file(`n${n}_reel.pending.json`), JSON.stringify({ at: now, reelOnly: true }));
    const stateFile = path.join(BASE, "reels_state.json");
    const state = fs.existsSync(stateFile) ? JSON.parse(fs.readFileSync(stateFile, "utf8")) : { last_at: null, done: {} };
    state.last_at = now;
    state.done[`${path.basename(dir)}/n${n}`] = `pending ${now}`;
    fs.writeFileSync(stateFile, JSON.stringify(state, null, 1));
    console.log(`릴스 미리보기 전송 — n${n}_reel.pending.json`);
    process.exit(0);
}

if (flag("preview")) {
    if (fs.existsSync(file(`n${n}_reel.pending.json`))) throw new Error(`n${n}은 릴스로 대기 중`);
    const form = new FormData();
    form.set("chat_id", tgChat());
    if (slides.length > 1) {
        form.set("media", JSON.stringify(slides.map((_, i) => ({ type: "photo", media: `attach://f${i}` }))));
        slides.forEach((s, i) => form.set(`f${i}`, new Blob([fs.readFileSync(s)], { type: "image/jpeg" }), path.basename(s)));
        await tg("sendMediaGroup", form);
    } else {
        form.set("photo", new Blob([fs.readFileSync(slides[0])], { type: "image/jpeg" }), path.basename(slides[0]));
        await tg("sendPhoto", form);
    }
    await tg("sendMessage", { chat_id: tgChat(), text: caption.slice(0, 4000) });
    fs.writeFileSync(file(`n${n}.pending.json`), JSON.stringify({ at: new Date().toISOString(), slides: slides.length }));
    await tg("sendMessage", {
        chat_id: tgChat(),
        text: `📰 ${DISPLAY} n${n} 미리보기 (${slides.length}장) — ${PUB.wait_minutes ?? 10}분 안에 "보류"라고 보내면 게시하지 않아요.`,
    });
    console.log(`미리보기 전송 — n${n}.pending.json`);
    process.exit(0);
}

const imageUrls = [];
for (const s of slides) {
    imageUrls.push(await putPublic(`${R2_PREFIX}/${path.basename(dir)}/n${n}/${path.basename(s)}`, s));
}
const altFile = file(`n${n}_alt.txt`);
const altLines = fs.existsSync(altFile) ? fs.readFileSync(altFile, "utf8").split("\n").map((l) => l.trim()).filter(Boolean) : [];
const headline = caption.split("\n")[0].trim();
const altTexts = slides.map((_, i) => altLines[i] || (i === 0 ? `${DISPLAY} 카드뉴스 표지: ${headline}` : `${DISPLAY} 카드뉴스 ${i + 1}/${slides.length}: ${headline}`));
exitIfCooling("카드뉴스");
await exitIfNoQuota("카드뉴스");
const result = await guardIG("카드뉴스", () => publishImages({ imageUrls, caption, altTexts }));
fs.writeFileSync(file(`n${n}.posted.json`), JSON.stringify({ ...result, slides: slides.length, at: new Date().toISOString() }, null, 2));
console.log(`게시 완료: ${result.permalink}`);

await tg("sendMessage", {
    chat_id: tgChat(),
    text: `📰 ${DISPLAY} n${n} 게시됨 (${slides.length}장)\n${headline.slice(0, 80)}\n${result.permalink}`,
}).catch(() => {});
