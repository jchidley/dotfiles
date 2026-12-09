#!/usr/bin/env node
import fs from 'node:fs';
import { fileURLToPath } from 'node:url';

const RESET = '\x1b[0m';
const DIM = '\x1b[2m';
const YELLOW = '\x1b[33m';
const RED = '\x1b[31m';

const clampRawPct = (n) => Math.max(0, Math.min(100, n));
const clampPct = (n) => Math.round(clampRawPct(n));
const WEEK_SECS = 7 * 86400;

function isPlainObject(value) {
  return Boolean(value) && typeof value === 'object' && !Array.isArray(value);
}

function rawRemainingPct(bucket) {
  if (!isPlainObject(bucket)) return null;
  if (typeof bucket.remaining_fraction === 'number' && Number.isFinite(bucket.remaining_fraction)) {
    return clampRawPct(bucket.remaining_fraction * 100);
  }
  if (typeof bucket.remaining_percentage === 'number' && Number.isFinite(bucket.remaining_percentage)) {
    return clampRawPct(bucket.remaining_percentage);
  }
  if (typeof bucket.remaining_percent === 'number' && Number.isFinite(bucket.remaining_percent)) {
    return clampRawPct(bucket.remaining_percent);
  }
  if (typeof bucket.used_percentage === 'number' && Number.isFinite(bucket.used_percentage)) {
    return clampRawPct(100 - bucket.used_percentage);
  }
  if (typeof bucket.used_percent === 'number' && Number.isFinite(bucket.used_percent)) {
    return clampRawPct(100 - bucket.used_percent);
  }
  if (typeof bucket.used_fraction === 'number' && Number.isFinite(bucket.used_fraction)) {
    return clampRawPct((1 - bucket.used_fraction) * 100);
  }
  return null;
}

function resetSeconds(bucket, nowMs) {
  if (!isPlainObject(bucket)) return null;
  let secs = null;
  const resetIn = bucket.reset_in_seconds ?? bucket.resetInSeconds;
  const resetTime = bucket.reset_time ?? bucket.resetTime;
  const resetsAt = bucket.resets_at ?? bucket.resetsAt;

  if (typeof resetIn === 'number' && Number.isFinite(resetIn)) {
    secs = resetIn;
  } else if (typeof resetTime === 'string') {
    const ms = Date.parse(resetTime) - nowMs;
    if (Number.isFinite(ms)) secs = ms / 1000;
  } else if (typeof resetsAt === 'number' && Number.isFinite(resetsAt)) {
    const epochSecs = resetsAt > 1e12 ? resetsAt / 1000 : resetsAt;
    secs = epochSecs - nowMs / 1000;
  } else if (typeof resetsAt === 'string') {
    const ms = Date.parse(resetsAt) - nowMs;
    if (Number.isFinite(ms)) secs = ms / 1000;
  }

  return secs == null ? null : Math.max(0, Math.floor(secs));
}

function formatDuration(secs) {
  const d = Math.floor(secs / 86400);
  const h = Math.floor((secs % 86400) / 3600);
  const m = Math.floor((secs % 3600) / 60);
  if (d > 0) return `${d}d${h}h`;
  if (h > 0) return `${h}h${m}m`;
  return `${m}m`;
}

function formatWeeklyPace(rawRemaining, secs) {
  if (rawRemaining == null || secs == null || secs <= 0 || secs >= WEEK_SECS) return '';
  const remainingDays = secs / 86400;
  const elapsedDays = (WEEK_SECS - secs) / 86400;
  if (elapsedDays < 0.125 || remainingDays < 0.25) return '';
  const pace = Math.round((100 - rawRemaining) / elapsedDays);
  const budget = Math.round(rawRemaining / remainingDays);
  return `${pace}%/d vs ${budget}%/d`;
}

function pickBucket(payload, windowRe, modelHint) {
  if (!isPlainObject(payload)) return null;
  const matches = [];

  for (const src of [payload.quota, payload.rate_limits]) {
    if (!isPlainObject(src)) continue;
    for (const [key, val] of Object.entries(src)) {
      if (isPlainObject(val) && windowRe.test(key)) {
        matches.push([key, val]);
      }
    }
  }

  if (Array.isArray(payload.quotas)) {
    for (const item of payload.quotas) {
      if (!isPlainObject(item)) continue;
      const key = String(item.id ?? item.bucket ?? item.label ?? '');
      if (key && windowRe.test(key)) {
        matches.push([key, item]);
      }
    }
  }

  if (!matches.length) return null;
  if (modelHint) {
    const family = /claude|sonnet|opus|haiku/i.test(modelHint)
      ? /claude|sonnet|opus|haiku|anthropic/i
      : /gemini/i;
    const preferred = matches.find(([k]) => family.test(k));
    if (preferred) return preferred[1];
  }
  return matches[0][1];
}

function colorize(text, level, enabled) {
  if (!enabled || !level) return text;
  const code = level === 'red' ? RED : YELLOW;
  return `${code}${text}${RESET}`;
}

function formatQuota(label, bucket, { nowMs, color, showReset, showWeeklyPace = false }) {
  const rawPct = rawRemainingPct(bucket);
  if (rawPct == null) return `${label} --`;
  const pct = Math.round(rawPct);
  const level = pct <= 10 ? 'red' : pct <= 30 ? 'yellow' : null;
  const pctText = colorize(`${pct}%`, level, color);
  let resetText = '';
  if (showReset) {
    const secs = resetSeconds(bucket, nowMs);
    if (secs != null) {
      const dur = formatDuration(secs);
      const paceText = showWeeklyPace ? formatWeeklyPace(rawPct, secs) : '';
      resetText = paceText ? ` (${dur}, ${paceText})` : ` (${dur})`;
    }
  }
  return `${label} ${pctText}${resetText}`;
}

export function formatStatusLine(data, { nowMs = Date.now(), color = !process.env.NO_COLOR } = {}) {
  const payload = isPlainObject(data) ? data : {};
  const model = payload.model?.display_name ?? payload.model?.id ?? 'unknown';
  const rawCtxUsed = payload.context_window?.used_percentage ?? payload.context_window?.used_percent;
  const ctxPct = typeof rawCtxUsed === 'number' && Number.isFinite(rawCtxUsed)
    ? clampPct(rawCtxUsed)
    : null;
  const ctxLevel = ctxPct == null ? null : ctxPct >= 90 ? 'red' : ctxPct >= 75 ? 'yellow' : null;
  const ctxText = ctxPct == null ? 'ctx --' : `ctx ${colorize(`${ctxPct}%`, ctxLevel, color)}`;
  const state = payload.agent_state ?? 'idle';

  const showReset = !(
    typeof payload.terminal_width === 'number' &&
    Number.isFinite(payload.terminal_width) &&
    payload.terminal_width < 80
  );

  const modelHint = `${payload.model?.id ?? ''} ${model}`;
  const b5h = pickBucket(payload, /5h|five[_-]?hour/i, modelHint);
  const b7d = pickBucket(payload, /7d|seven[_-]?day|week/i, modelHint);

  const sep = color ? ` ${DIM}|${RESET} ` : ' | ';
  const parts = [
    model,
    ctxText,
    formatQuota('5h', b5h, { nowMs, color, showReset }),
    formatQuota('7d', b7d, { nowMs, color, showReset, showWeeklyPace: true }),
    state,
  ];
  return parts.join(sep);
}

function isDirectExecution() {
  try {
    if (!process.argv[1]) return false;
    return fs.realpathSync(fileURLToPath(import.meta.url)) === fs.realpathSync(process.argv[1]);
  } catch {
    return false;
  }
}

if (isDirectExecution()) {
  try {
    const raw = fs.readFileSync(0, 'utf8');
    if (process.env.AGY_STATUSLINE_DUMP) {
      try { fs.writeFileSync(process.env.AGY_STATUSLINE_DUMP, raw); } catch {}
    }
    let data = {};
    try {
      data = JSON.parse(raw || '{}');
    } catch {
      data = {};
    }
    process.stdout.write(formatStatusLine(data) + '\n');
  } catch {
    try {
      process.stdout.write(formatStatusLine({}) + '\n');
    } catch {}
  }
}
