/**
 * 인스타그램 게시물·계정 성과 수집기 (조회수·도달·저장·공유·팔로우 유입·인구통계).
 * 토큰 값은 절대 출력하지 않으며, 오류 시 자동 마스킹(redactSecrets)을 적용한다.
 *
 * Usage: node scripts/insights.mjs [--limit 200] [--if-older 360]
 */
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { loadBrand } from "../lib/brand.mjs";
import { ROOT, arg, dataRoot, need, redactSecrets, resolvePythonBin } from "../lib/env.mjs";

const BRAND = loadBrand();
const TZ_OFFSET_S = (BRAND.publishing.timezone_offset_hours ?? 9) * 3600;
const VERSION = process.env.IG_API_VERSION || "v23.0";
const T = need("IG_ACCESS_TOKEN");
const U = need("IG_USER_ID");
const BASE = dataRoot();
fs.mkdirSync(BASE, { recursive: true });

const GRAPH_HOST = T.startsWith("EAA") ? "https://graph.facebook.com" : "https://graph.instagram.com";
const PYTHON_BIN = resolvePythonBin();

async function g(apiPath, q = {}) {
    try {
        const qs = new URLSearchParams({ ...q, access_token: T });
        const r = await fetch(`${GRAPH_HOST}/${VERSION}/${apiPath}?${qs}`, {
            signal: AbortSignal.timeout(25000),
        });
        return await r.json();
    } catch (err) {
        throw new Error(`IG insights 오류: ${redactSecrets(err.message || err)}`);
    }
}

const limit = Math.min(500, Math.max(1, Number(arg("limit") || 200)));
const out = path.join(BASE, "insights.json");
const old = fs.existsSync(out) ? JSON.parse(fs.readFileSync(out, "utf8")) : { posts: {} };
const olderMin = Number(arg("if-older") || 0);
if (olderMin && old.updated_at && Date.now() - Date.parse(old.updated_at) < olderMin * 60000) {
    console.log(`성과 수집 생략 (${Math.round((Date.now() - Date.parse(old.updated_at)) / 60000)}분 전 완료)`);
    process.exit(0);
}

let page = await g(`${U}/media`, {
    fields: "id,caption,media_type,media_product_type,timestamp,permalink,like_count,comments_count",
    limit: "50",
});
const media = [];
while (page.data && media.length < limit) {
    media.push(...page.data);
    if (!page.paging?.next) break;
    const nextResp = await fetch(page.paging.next, { signal: AbortSignal.timeout(25000) });
    page = await nextResp.json();
}

const metricsFor = (m) =>
    m.media_product_type === "STORY"
        ? null
        : m.media_product_type === "REELS"
            ? "views,reach,saved,shares,total_interactions,likes,comments,ig_reels_avg_watch_time,ig_reels_video_view_total_time,reels_skip_rate"
            : "views,reach,saved,shares,total_interactions,likes,comments,follows,profile_visits";

for (const m of media) {
    const mt = metricsFor(m);
    const ins = mt ? await g(`${m.id}/insights`, { metric: mt }) : {};
    const v = Object.fromEntries((ins.data || []).map((d) => [d.name, d.values?.[0]?.value ?? null]));
    if (ins.error && mt) {
        const ins2 = await g(`${m.id}/insights`, { metric: "views,reach,saved,shares,total_interactions" });
        Object.assign(v, Object.fromEntries((ins2.data || []).map((d) => [d.name, d.values?.[0]?.value ?? null])));
    }
    const local = new Date(Date.parse(m.timestamp) + TZ_OFFSET_S * 1000);
    old.posts[m.id] = {
        id: m.id,
        permalink: m.permalink,
        type: m.media_product_type === "REELS" ? "REELS" : m.media_type,
        at: m.timestamp,
        local_date: local.toISOString().slice(0, 10),
        local_hour: local.getUTCHours(),
        dow: local.getUTCDay(),
        title: (m.caption || "").split("\n")[0].slice(0, 90),
        tags: (m.caption || "").match(/#[^\s#]+/g) || [],
        caption_len: (m.caption || "").length,
        likes: m.like_count,
        comments: m.comments_count,
        ...v,
        age_h: Math.round((Date.now() - Date.parse(m.timestamp)) / 3600e3),
        checked_at: new Date().toISOString(),
    };
}

const acct = old.account || (old.account = { days: {} });
acct.days = acct.days || {};
const DAY = 86400;
const until = Math.floor(Date.now() / 1000);
const since = until - 29 * DAY;
const fc = await g(`${U}/insights`, { metric: "follower_count", period: "day", since: String(since), until: String(until) });
for (const v of fc.data?.[0]?.values || []) {
    const d = new Date(Date.parse(v.end_time) + (TZ_OFFSET_S - DAY) * 1000).toISOString().slice(0, 10);
    (acct.days[d] ||= {}).new_followers = v.value;
}

const TOTAL = "reach,views,accounts_engaged,total_interactions,likes,comments,shares,saves,replies,profile_links_taps,follows_and_unfollows";
const midnight = Math.floor((until + TZ_OFFSET_S) / DAY) * DAY - TZ_OFFSET_S;
const redo = acct.daysVersion !== 2;
for (let k = 14; k >= 0; k -= 1) {
    const s0 = midnight - k * DAY;
    const e0 = k === 0 ? until : s0 + DAY;
    const d = new Date((s0 + TZ_OFFSET_S) * 1000).toISOString().slice(0, 10);
    if (!redo && acct.days[d]?.reach != null && k > 2) continue;
    if (e0 - s0 < 600) continue;
    const j = await g(`${U}/insights`, { metric: TOTAL, period: "day", metric_type: "total_value", since: String(s0), until: String(e0) });
    const row = (acct.days[d] ||= {});
    for (const x of j.data || []) {
        const tv = x.total_value || {};
        row[x.name] = x.name === "follows_and_unfollows"
            ? Object.fromEntries((tv.breakdowns?.[0]?.results || []).map((r) => [r.dimension_values?.[0], r.value]))
            : tv.value ?? null;
    }
    if (k === 0) row.partial_until = new Date(e0 * 1000).toISOString();
    else delete row.partial_until;
}
acct.daysVersion = 2;

const of = await g(`${U}/insights`, { metric: "online_followers", period: "lifetime" });
const ofv = of.data?.[0]?.values?.at(-1)?.value;
if (ofv && Object.keys(ofv).length) acct.online_followers = ofv;

acct.demographics = acct.demographics || {};
for (const bd of ["age", "gender", "city"]) {
    const j = await g(`${U}/insights`, { metric: "follower_demographics", period: "lifetime", metric_type: "total_value", breakdown: bd });
    const r = j.data?.[0]?.total_value?.breakdowns?.[0]?.results;
    if (r) acct.demographics[bd] = Object.fromEntries(r.map((x) => [x.dimension_values.join(" "), x.value]));
}

const prof = await g(U, { fields: "followers_count,follows_count,media_count" });
acct.profile = { followers: prof.followers_count, follows: prof.follows_count, media: prof.media_count, at: new Date().toISOString() };
old.updated_at = new Date().toISOString();
fs.writeFileSync(out, JSON.stringify(old, null, 1));
console.log(`게시물 ${media.length}개 성과 저장: ${out}`);

execFileSync(PYTHON_BIN, [path.join(ROOT, "scripts", "insights_report.py")], { stdio: "ignore" });
console.log(`요약 리포트 생성 완료: ${path.join(BASE, "insights_summary.md")}`);
