import fs from "node:fs";
import path from "node:path";

const TAIL_BYTES = 131072;

const THRESHOLDS = {
  yellowTokens: Number(process.env.AGY_WATCHDOG_YELLOW_TOKENS) || 180000,
  redTokens: Number(process.env.AGY_WATCHDOG_RED_TOKENS) || 260000,
  yellowSteps: Number(process.env.AGY_WATCHDOG_YELLOW_STEPS) || 140,
  redSteps: Number(process.env.AGY_WATCHDOG_RED_STEPS) || 220,
  yellowKb: Number(process.env.AGY_WATCHDOG_YELLOW_KB) || 800,
  redKb: Number(process.env.AGY_WATCHDOG_RED_KB) || 1400,
};

function readPayload() {
  const raw = fs.readFileSync(0, "utf8").trim();
  if (!raw) return null;
  const parsed = JSON.parse(raw);
  return parsed && typeof parsed === "object" ? parsed : null;
}

function statBytes(filePath) {
  if (!filePath) return 0;
  try {
    return fs.statSync(filePath).size;
  } catch {
    return 0;
  }
}

function measureTranscriptBytes(transcriptPath) {
  if (!transcriptPath) return { bytes: 0, measuredFile: "" };
  const fullPath = path.join(path.dirname(transcriptPath), "transcript_full.jsonl");
  const fullBytes = statBytes(fullPath);
  if (fullBytes > 0) return { bytes: fullBytes, measuredFile: fullPath };
  const compactBytes = statBytes(transcriptPath);
  return { bytes: compactBytes, measuredFile: compactBytes > 0 ? transcriptPath : "" };
}

function readLatestTokens(transcriptPath) {
  if (!transcriptPath) return 0;
  let fd;
  try {
    const size = fs.statSync(transcriptPath).size;
    if (size <= 0) return 0;
    const toRead = Math.min(size, TAIL_BYTES);
    const start = size - toRead;
    const buf = Buffer.allocUnsafe(toRead);
    fd = fs.openSync(transcriptPath, "r");
    const bytesRead = fs.readSync(fd, buf, 0, toRead, start);
    const lines = buf.subarray(0, bytesRead).toString("utf8").split(/\r?\n/);
    for (let i = lines.length - 1; i >= 0; i--) {
      const line = lines[i].trim();
      if (!line) continue;
      try {
        const entry = JSON.parse(line);
        const hasInput = Number.isFinite(entry?.input_tokens);
        const hasCache = Number.isFinite(entry?.cache_read_tokens);
        if (!hasInput && !hasCache) continue;
        const total = (hasInput ? entry.input_tokens : 0) + (hasCache ? entry.cache_read_tokens : 0);
        if (total > 0) return total;
      } catch {
        continue;
      }
    }
    return 0;
  } catch {
    return 0;
  } finally {
    if (fd !== undefined) {
      try {
        fs.closeSync(fd);
      } catch {
        // Ignore close error on read-only handle
      }
    }
  }
}

function formatMetricLabel(tokens, kb) {
  return tokens > 0 ? `${Math.round(tokens / 1000)}k tokens` : `~${kb} KB`;
}

function loadState(statePath) {
  const fallback = { yellowFired: false, redFired: false };
  if (!statePath) return fallback;
  try {
    const parsed = JSON.parse(fs.readFileSync(statePath, "utf8"));
    return {
      yellowFired: Boolean(parsed?.yellowFired),
      redFired: Boolean(parsed?.redFired),
    };
  } catch {
    return fallback;
  }
}

function saveState(statePath, state) {
  if (!statePath) return;
  fs.mkdirSync(path.dirname(statePath), { recursive: true });
  fs.writeFileSync(statePath, JSON.stringify(state, null, 2) + "\n", "utf8");
}

function buildOutput(level, metricLabel, steps, stateMdPath) {
  const messages = {
    RED: `[Context Watchdog — RED: ${metricLabel} / ${steps} steps] Start your reply with a 1-line RED warning showing this watchdog status to the user, finalize \`${stateMdPath}\` (<= 15 lines), proactively recommend switching to a fresh conversation now, and include a ready-to-paste handoff prompt referencing \`${stateMdPath}\` (fenced with four backticks) right in this reply.`,
    YELLOW: `[Context Watchdog — YELLOW: ${metricLabel} / ${steps} steps] Start your reply with a 1-line notice showing this watchdog status to the user, create or update \`${stateMdPath}\` (<= 15 lines: verbatim goal, fixed constraints, completed, in-progress, touched files), and proactively pick a clean breakpoint to suggest switching conversations with a ready-to-paste handoff prompt referencing \`${stateMdPath}\` (fenced with four backticks) right in that reply.`,
  };
  return {
    injectSteps: [
      {
        systemMessage: {
          systemMessage: messages[level],
        },
      },
    ],
    terminationBehavior: "",
  };
}

function main() {
  const payload = readPayload();
  if (!payload) {
    process.stdout.write("{}\n");
    return;
  }

  const transcriptPath = typeof payload.transcriptPath === "string" ? payload.transcriptPath : "";
  const artifactDir = typeof payload.artifactDirectoryPath === "string" ? payload.artifactDirectoryPath : "";
  const steps = Number(payload.initialNumSteps) || 0;

  const tokens = readLatestTokens(transcriptPath);
  const { bytes, measuredFile } = measureTranscriptBytes(transcriptPath);
  const kb = Math.round(bytes / 1024);

  const statePath = artifactDir ? path.join(artifactDir, "context-watchdog.state.json") : "";
  const stateMdPath = artifactDir ? path.join(artifactDir, "STATE.md") : "STATE.md";
  const state = loadState(statePath);

  const hitRed = (tokens > 0 ? tokens >= THRESHOLDS.redTokens : kb >= THRESHOLDS.redKb) || steps >= THRESHOLDS.redSteps;
  const hitYellow = (tokens > 0 ? tokens >= THRESHOLDS.yellowTokens : kb >= THRESHOLDS.yellowKb) || steps >= THRESHOLDS.yellowSteps;

  let level = null;
  if (!state.redFired && hitRed) {
    level = "RED";
    state.yellowFired = true;
    state.redFired = true;
  } else if (!state.yellowFired && hitYellow) {
    level = "YELLOW";
    state.yellowFired = true;
  }

  if (!level) {
    process.stdout.write("{}\n");
    return;
  }

  saveState(statePath, {
    ...state,
    lastSeenAt: new Date().toISOString(),
    lastTokens: tokens,
    lastSteps: steps,
    lastKb: kb,
    lastEmittedLevel: level,
    lastStdinKeys: Object.keys(payload).sort(),
    measuredFile,
  });

  process.stdout.write(JSON.stringify(buildOutput(level, formatMetricLabel(tokens, kb), steps, stateMdPath)) + "\n");
}

try {
  main();
} catch {
  process.stdout.write("{}\n");
}
