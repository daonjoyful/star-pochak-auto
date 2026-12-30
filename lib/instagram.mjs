/**
 * Instagram API with Instagram Login 클라이언트.
 * - 모든 HTTP 요청에 타임아웃 적용
 * - 오류 메시지에서 access_token을 자동 마스킹(redactSecrets)
 */
import { need, redactSecrets } from "./env.mjs";

const VERSION = process.env.IG_API_VERSION || "v23.0";
const FETCH_TIMEOUT_MS = 30000;

function graphBase(token) {
    const host = String(token || "").startsWith("EAA") ? "https://graph.facebook.com" : "https://graph.instagram.com";
    return `${host}/${VERSION}`;
}

let PREFIX = "";
export function useAccount(prefix = "") {
    PREFIX = prefix;
}

function delay(ms) {
    return new Promise((resolve) => setTimeout(resolve, ms));
}

async function safeFetch(url, options = {}) {
    try {
        return await fetch(url, { ...options, signal: AbortSignal.timeout(FETCH_TIMEOUT_MS) });
    } catch (err) {
        throw new Error(`IG 네트워크 오류: ${redactSecrets(err.message || err)}`);
    }
}

async function graph(method, apiPath, params = {}) {
    const token = need(`${PREFIX}IG_ACCESS_TOKEN`);
    const url = new URL(`${graphBase(token)}${apiPath}`);
    const body = new URLSearchParams({ ...params, access_token: token });
    const response = method === "GET"
        ? await safeFetch(`${url}?${body}`)
        : await safeFetch(url, { method, body });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok || payload.error) {
        throw new Error(`IG ${apiPath}: ${redactSecrets(payload.error?.message || response.status)}`);
    }
    return payload;
}

/**
 * 60일 장기 토큰 갱신 (발급 24시간 이후부터 만료 전까지 갱신 가능, 갱신 시 60일 연장).
 */
export async function refreshToken() {
    const qs = new URLSearchParams({
        grant_type: "ig_refresh_token",
        access_token: need(`${PREFIX}IG_ACCESS_TOKEN`),
    });
    const response = await safeFetch(`https://graph.instagram.com/refresh_access_token?${qs}`);
    const payload = await response.json().catch(() => ({}));
    if (!response.ok || payload.error || !payload.access_token) {
        throw new Error(`IG refresh: ${redactSecrets(payload.error?.message || "no token")}`);
    }
    return { token: payload.access_token, expiresIn: payload.expires_in };
}

export async function me() {
    const token = need(`${PREFIX}IG_ACCESS_TOKEN`);
    if (token.startsWith("EAA")) {
        const userId = need(`${PREFIX}IG_USER_ID`);
        return graph("GET", `/${userId}`, { fields: "id,username,name,followers_count,media_count" });
    }
    return graph("GET", "/me", { fields: "user_id,username,account_type" });
}

async function waitFinished(id, tries = 40) {
    for (let i = 0; i < tries; i += 1) {
        const { status_code: status } = await graph("GET", `/${id}`, { fields: "status_code" });
        if (status === "FINISHED") return;
        if (status === "ERROR" || status === "EXPIRED") throw new Error(`IG container ${id} ${status}`);
        await delay(10000);
    }
    throw new Error(`IG container ${id} 인코딩 시간 초과`);
}

/**
 * 릴스 게시 (Instagram Login API는 공개 video_url 필수).
 */
export async function publishReel({ videoUrl, caption, coverOffsetMs = 0, coverUrl = null, shareToFeed = true }) {
    const userId = need(`${PREFIX}IG_USER_ID`);
    const container = await graph("POST", `/${userId}/media`, {
        media_type: "REELS",
        video_url: videoUrl,
        caption,
        share_to_feed: shareToFeed ? "true" : "false",
        ...(coverUrl ? { cover_url: coverUrl } : { thumb_offset: String(coverOffsetMs) }),
    });

    for (let i = 0; i < 40; i += 1) {
        const { status_code: status } = await graph("GET", `/${container.id}`, { fields: "status_code" });
        if (status === "FINISHED") break;
        if (status === "ERROR" || status === "EXPIRED") throw new Error(`IG container ${status}`);
        await delay(15000);
    }

    const published = await graph("POST", `/${userId}/media_publish`, { creation_id: container.id });
    const { permalink } = await graph("GET", `/${published.id}`, { fields: "permalink" });
    return { mediaId: published.id, permalink };
}

/**
 * 단일 이미지 또는 2~10장 이미지 캐러셀 게시 (alt_text 지원).
 */
export async function publishImages({ imageUrls, caption, altTexts = [] }) {
    if (!imageUrls.length || imageUrls.length > 10) {
        throw new Error(`이미지는 1~10장이어야 합니다 (현재 ${imageUrls.length}장)`);
    }
    const userId = need(`${PREFIX}IG_USER_ID`);
    let creation;
    if (imageUrls.length === 1) {
        creation = await graph("POST", `/${userId}/media`, {
            image_url: imageUrls[0],
            caption,
            ...(altTexts[0] ? { alt_text: altTexts[0] } : {}),
        });
    } else {
        const children = [];
        for (const [i, url] of imageUrls.entries()) {
            const child = await graph("POST", `/${userId}/media`, {
                image_url: url,
                is_carousel_item: "true",
                ...(altTexts[i] ? { alt_text: altTexts[i] } : {}),
            });
            children.push(child.id);
        }
        for (const id of children) await waitFinished(id, 12);
        creation = await graph("POST", `/${userId}/media`, {
            media_type: "CAROUSEL",
            children: children.join(","),
            caption,
        });
    }
    await waitFinished(creation.id, 12);
    const published = await graph("POST", `/${userId}/media_publish`, { creation_id: creation.id });
    const { permalink } = await graph("GET", `/${published.id}`, { fields: "permalink" });
    return { mediaId: published.id, permalink };
}

/**
 * 24시간 게시 한도(quota_usage / quota_total) 조회. 실패 시 null.
 */
export async function publishingQuota() {
    try {
        const userId = need(`${PREFIX}IG_USER_ID`);
        const { data } = await graph("GET", `/${userId}/content_publishing_limit`, { fields: "quota_usage,config" });
        return { used: data[0].quota_usage, total: data[0].config.quota_total };
    } catch {
        return null;
    }
}

/**
 * 9:16 이미지 스토리 1장 게시.
 */
export async function publishStory({ imageUrl }) {
    const userId = need(`${PREFIX}IG_USER_ID`);
    const creation = await graph("POST", `/${userId}/media`, { media_type: "STORIES", image_url: imageUrl });
    await waitFinished(creation.id, 12);
    const published = await graph("POST", `/${userId}/media_publish`, { creation_id: creation.id });
    return { mediaId: published.id };
}

/**
 * 단일 게시물 조회수 조회 (실패 시 0).
 */
export async function mediaViews(id) {
    try {
        const r = await graph("GET", `/${id}/insights`, { metric: "views" });
        return r.data?.[0]?.values?.[0]?.value ?? r.data?.[0]?.total_value?.value ?? 0;
    } catch {
        return 0;
    }
}
