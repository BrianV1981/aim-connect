/**
 * Pure helpers for `aim-joshua-vessel` (`os_mode === 'joshua-vessel'`) detection,
 * Baton-Relay `GEN #N` status formatting, and OpenCode default launch affinity (#440).
 */

export const DEFAULT_VESSEL_CONTEXT_WINDOW = 1_000_000;
export const DEFAULT_VESSEL_WARN_TOKENS = 300_000;
export const DEFAULT_VESSEL_CLIFF_TOKENS = 500_000;

export function isJoshuaVesselItem(item) {
  return Boolean(
    item && (item.os_mode === 'joshua-vessel' || item.controlled_memory === true)
  );
}

export function resolveVesselTelemetry(item) {
  const isVessel = isJoshuaVesselItem(item);
  const meta = (item && typeof item.vessel_meta === 'object' && item.vessel_meta) || {};
  const rawTemplate = String(meta.template || 'personal').trim().toLowerCase();
  const template = ['personal', 'concierge', 'analyst'].includes(rawTemplate)
    ? rawTemplate
    : 'personal';
  const genNumber = Math.max(1, Number(meta.gen_number || 1) || 1);
  const contextWindow = Math.max(
    32_000,
    Number(meta.context_window || item?.tokens_limit || DEFAULT_VESSEL_CONTEXT_WINDOW) ||
      DEFAULT_VESSEL_CONTEXT_WINDOW
  );
  const warnTokens = Math.max(
    1_000,
    Number(meta.warn_tokens || DEFAULT_VESSEL_WARN_TOKENS) || DEFAULT_VESSEL_WARN_TOKENS
  );
  const cliffTokens = Math.max(
    warnTokens + 1,
    Number(meta.cliff_tokens || DEFAULT_VESSEL_CLIFF_TOKENS) || DEFAULT_VESSEL_CLIFF_TOKENS
  );
  const warnPct = Math.min(95, Math.max(5, Math.round((warnTokens / contextWindow) * 1000) / 10));
  const cliffPct = Math.min(
    98,
    Math.max(warnPct + 2, Math.round((cliffTokens / contextWindow) * 1000) / 10)
  );

  return {
    isVessel,
    vesselName: String(meta.vessel_name || item?.session_name || 'J.O.S.H.U.A. Vessel').trim(),
    template,
    templateLabel: template.toUpperCase(),
    genNumber,
    handoffArmed: Boolean(meta.handoff_armed),
    messageCount: Math.max(0, Number(meta.message_count || 0) || 0),
    wikiPageCount: Math.max(0, Number(meta.wiki_page_count || 0) || 0),
    twoTierAutonomy: meta.two_tier_autonomy !== false,
    contextWindow,
    warnTokens,
    cliffTokens,
    warnPct,
    cliffPct,
    defaultHarness: String(meta.default_harness || 'opencode'),
    defaultProvider: String(meta.default_provider || 'deepseek'),
  };
}

export function formatVesselMeterHeader(item, effectiveTier = 'normal') {
  const v = resolveVesselTelemetry(item);
  const cliffK = Math.round(v.cliffTokens / 1000);
  if (effectiveTier === 'critical') {
    return `GEN #${v.genNumber} · ${cliffK}K ROLLOVER`;
  }
  if (v.handoffArmed || effectiveTier === 'warning') {
    return `GEN #${v.genNumber} · RELAY ARMED`;
  }
  return `GEN #${v.genNumber} · AUTO-MEM`;
}

export function resolveRepoLaunchAgent(repo, selectedAgent = 'agy') {
  const cleanSelected = String(selectedAgent || 'agy').trim().toLowerCase() || 'agy';
  if (repo && repo.os_mode === 'joshua-vessel') {
    if (cleanSelected === 'agy') {
      return String(repo.default_harness || 'opencode').trim().toLowerCase() || 'opencode';
    }
  }
  return cleanSelected;
}
