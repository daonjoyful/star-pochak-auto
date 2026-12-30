import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

export const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

const envFile = path.join(ROOT, ".env");
if (fs.existsSync(envFile)) {
    process.loadEnvFile(envFile);
}

/**
 * 오류 로그·텔레그램 알림에 민감한 토큰이 섞여 나가지 않도록 마스킹한다.
 */
export function redactSecrets(input) {
    let text = String(input ?? "");
    const secretKeys = ["IG_ACCESS_TOKEN", "TELEGRAM_BOT_TOKEN"];
    for (const key of secretKeys) {
        const val = process.env[key];
        if (val && val.length >= 12) {
            text = text.split(val).join(`[REDACTED:${key}]`);
        }
    }
    return text
        .replace(/access_token=[^&\s"']+/gi, "access_token=[REDACTED]")
        .replace(/bot\d+:[A-Za-z0-9_-]{20,}/g, "bot[REDACTED]")
        .replace(/\b(?:IGAA|IGQV|EAAG|EAA)[A-Za-z0-9_-]{20,}\b/g, "[REDACTED_TOKEN]");
}

export function need(name) {
    const value = process.env[name]?.trim();
    if (!value) throw new Error(`${name}이(가) .env에 없습니다. .env.example을 참고해 설정해 주세요.`);
    return value;
}

export function arg(name, fallback = null) {
    const i = process.argv.indexOf(`--${name}`);
    return i >= 0 && i + 1 < process.argv.length ? process.argv[i + 1] : fallback;
}

export function flag(name) {
    return process.argv.includes(`--${name}`);
}

/**
 * 데이터 기본 디렉터리 반환 (기본값: <ROOT>/data/feed).
 */
export function dataRoot() {
    const custom = process.env.DATA_DIR?.trim();
    return custom ? path.resolve(ROOT, custom) : path.join(ROOT, "data", "feed");
}

/**
 * 경로 탈출(../)을 방지해 ROOT 하위 안전한 경로만 허용한다.
 */
export function resolveSafePath(targetPath, baseDir = ROOT) {
    if (!targetPath) throw new Error("경로 인자가 비어 있습니다.");
    const resolvedBase = path.resolve(baseDir);
    const resolvedTarget = path.resolve(ROOT, targetPath);
    if (resolvedTarget !== resolvedBase && !resolvedTarget.startsWith(resolvedBase + path.sep)) {
        throw new Error(`허용되지 않은 경로입니다 (기준 디렉터리 밖): ${targetPath}`);
    }
    return resolvedTarget;
}

/**
 * 양의 정수 인자 검증 (정규식 인젝션 및 잘못된 파일명 방지).
 */
export function requirePositiveInt(value, label = "n") {
    const str = String(value ?? "").trim();
    if (!/^[1-9]\d{0,4}$/.test(str)) {
        throw new Error(`--${label} 값은 1~99999 사이의 양의 정수여야 합니다 (입력값: ${str || "없음"})`);
    }
    return str;
}

/**
 * Windows(작업 스케줄러 포함) · macOS · Linux 공용 Python 실행 파일 자동 탐색.
 */
export function resolvePythonBin() {
    const custom = process.env.PYTHON_BIN?.trim();
    if (custom && custom !== "python" && custom !== "python3" && fs.existsSync(custom)) return custom;
    if (process.platform === "win32" && process.env.LOCALAPPDATA) {
        const pyRoot = path.join(process.env.LOCALAPPDATA, "Programs", "Python");
        if (fs.existsSync(pyRoot)) {
            const dirs = fs.readdirSync(pyRoot).filter((d) => /^Python3\d+$/i.test(d)).sort().reverse();
            for (const d of dirs) {
                const exe = path.join(pyRoot, d, "python.exe");
                if (fs.existsSync(exe)) return exe;
            }
        }
    }
    return custom || (process.platform === "win32" ? "python" : "python3");
}
