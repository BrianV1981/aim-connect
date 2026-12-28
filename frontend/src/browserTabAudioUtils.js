// Per-tab Speaker (Mute / Unmute) helpers for Co-Pilot Browser (#423)

export function toggleTabMutedInList(tabs = [], targetId, nextMuted) {
  const list = Array.isArray(tabs) ? tabs : [];
  if (!targetId) return list;
  return list.map((t) =>
    t?.id === targetId
      ? {
          ...t,
          muted: nextMuted === undefined ? !Boolean(t.muted) : Boolean(nextMuted),
        }
      : t
  );
}

export function resolveTabSpeakerUi(tab, tabLabel = 'tab') {
  const muted = Boolean(tab?.muted);
  return {
    muted,
    icon: muted ? 'volumeOff' : 'volume',
    ariaLabel: muted ? `Unmute ${tabLabel}` : `Mute ${tabLabel}`,
    title: muted ? 'Tab muted — click to unmute audio' : 'Click to mute tab audio',
  };
}
