import fs from "node:fs";
import path from "node:path";
import { ROOT } from "./env.mjs";

const DEFAULTS = {
    brand_name: "YOUR_MAGAZINE",
    display_name: "마이매거진",
    handle: "@your_magazine",
    tagline: "Issues · Trends · News",
    footer_cta: "매일 핵심 이슈 요약",
    story_cta: "전체 기사는 피드에서",
    reel_cta: "팔로우하면 속보 먼저",
    accent_rgb: [108, 224, 232],
    accent_bright_rgb: [134, 234, 242],
    r2_prefix: "cardnews",
    publishing: {
        daily_max: 16,
        card_gap_min: 60,
        wait_minutes: 10,
        feed_quota_reserve: 30,
        story_every_hours: 4,
        story_max_per_batch: 3,
        max_hashtags: 5,
        timezone_offset_hours: 9,
    },
};

let cached = null;

/**
 * config/brand.json(없으면 config/brand.example.json)을 읽어 브랜드·운영 설정을 반환한다.
 */
export function loadBrand() {
    if (cached) return cached;
    const candidates = [
        path.join(ROOT, "config", "brand.json"),
        path.join(ROOT, "config", "brand.example.json"),
    ];
    let loaded = {};
    for (const file of candidates) {
        if (fs.existsSync(file)) {
            loaded = JSON.parse(fs.readFileSync(file, "utf8"));
            break;
        }
    }
    cached = {
        ...DEFAULTS,
        ...loaded,
        publishing: {
            ...DEFAULTS.publishing,
            ...(loaded.publishing || {}),
        },
    };
    return cached;
}
