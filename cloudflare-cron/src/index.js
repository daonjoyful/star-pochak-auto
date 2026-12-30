/**
 * @star.pochak 정시 릴스 크론 트리거 (Cloudflare Workers Cron → GitHub Actions workflow_dispatch).
 * GitHub 자체 크론의 30~90분 지연·누락 문제를 없애기 위해
 * 매일 KST 11:45 / 16:45 / 20:45 정각에 1ms HTTP 요청으로 GitHub Actions를 즉시 기동합니다.
 */
export default {
  async scheduled(event, env, ctx) {
    const owner = env.GH_OWNER || "daonjoyful";
    const repo = env.GH_REPO || "star-pochak-auto";
    const workflow = env.GH_WORKFLOW || "star-pochak-reels.yml";
    const url = `https://api.github.com/repos/${owner}/${repo}/actions/workflows/${workflow}/dispatches`;

    const res = await fetch(url, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${env.GH_PAT}`,
        Accept: "application/vnd.github+json",
        "User-Agent": "star-pochak-cron-worker",
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        ref: "main",
        inputs: { dry_run: "false" },
      }),
    });

    if (!res.ok) {
      const errText = await res.text().catch(() => "");
      console.error(`GitHub dispatch failed: ${res.status} ${errText}`);
      // 실패 시 텔레그램 즉시 경고 (선택적 시크릿 있을 때)
      if (env.TELEGRAM_BOT_TOKEN && env.TELEGRAM_CHAT_ID) {
        await fetch(`https://api.telegram.org/bot${env.TELEGRAM_BOT_TOKEN}/sendMessage`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            chat_id: env.TELEGRAM_CHAT_ID,
            text: `⚠️ [엔터 포착 크론 경고] GitHub Actions 기동 실패 (${res.status}) — 토큰 또는 워크플로를 확인해 주세요.`,
          }),
        }).catch(() => {});
      }
      throw new Error(`Dispatch failed: ${res.status}`);
    }
    console.log(`Dispatched ${workflow} at ${new Date().toISOString()} (cron=${event.cron})`);
  },

  async fetch() {
    return new Response("star-pochak-cron active (KST 11:45 / 16:45 / 20:45)", { status: 200 });
  },
};
