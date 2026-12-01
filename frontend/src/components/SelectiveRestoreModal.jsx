import { useEffect, useMemo, useState } from 'react';
import Icon from './Icons';

export default function SelectiveRestoreModal({
  isOpen,
  busy = false,
  onClose,
  onRestoreSelected,
  onRestoreAll,
}) {
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [snapshot, setSnapshot] = useState(null);
  const [query, setQuery] = useState('');
  const [selectedSet, setSelectedSet] = useState(() => new Set());

  useEffect(() => {
    if (!isOpen) return;
    let cancelled = false;
    setLoading(true);
    setError('');
    setQuery('');
    fetch('/api/tmux/resurrect/snapshot')
      .then(async (res) => {
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
          throw new Error(data.detail || 'Failed to load saved workspace snapshot');
        }
        return data;
      })
      .then((data) => {
        if (cancelled) return;
        setSnapshot(data);
        const initial = new Set(
          (data?.sessions || [])
            .filter((s) => !s.active)
            .map((s) => s.session_name)
        );
        if (initial.size === 0 && Array.isArray(data?.sessions)) {
          data.sessions.forEach((s) => initial.add(s.session_name));
        }
        setSelectedSet(initial);
      })
      .catch((err) => {
        if (!cancelled) {
          setError(err.message || 'Unable to inspect saved snapshot');
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [isOpen]);

  const allSessions = useMemo(() => snapshot?.sessions || [], [snapshot]);

  const filteredSessions = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return allSessions;
    return allSessions.filter((item) => {
      const hay = `${item.session_name} ${(item.agents || []).join(' ')} ${item.cwd || ''}`.toLowerCase();
      return hay.includes(q);
    });
  }, [allSessions, query]);

  if (!isOpen) return null;

  const toggleSession = (name) => {
    setSelectedSet((prev) => {
      const next = new Set(prev);
      if (next.has(name)) next.delete(name);
      else next.add(name);
      return next;
    });
  };

  const selectAllVisible = () => {
    setSelectedSet((prev) => {
      const next = new Set(prev);
      filteredSessions.forEach((s) => next.add(s.session_name));
      return next;
    });
  };

  const clearSelection = () => {
    setSelectedSet(new Set());
  };

  const selectedList = allSessions
    .filter((s) => selectedSet.has(s.session_name))
    .map((s) => s.session_name);

  return (
    <div
      className="modal-veil"
      role="dialog"
      aria-modal="true"
      onClick={onClose}
      onKeyDown={(e) => {
        if (e.key === 'Escape') onClose?.();
      }}
    >
      <div
        className="ld-modal-card wide"
        style={{ width: 'min(580px, 95vw)', maxHeight: '86vh', display: 'flex', flexDirection: 'column' }}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="modal-header-bar">
          <div>
            <div
              style={{
                fontFamily: 'var(--font-mono)',
                fontSize: '14.5px',
                fontWeight: 700,
                display: 'flex',
                alignItems: 'center',
                gap: '8px',
                color: 'var(--text-primary)',
              }}
            >
              <span style={{ color: 'var(--accent)', display: 'flex' }}>
                <Icon name="refresh" size={15} />
              </span>
              <span>SELECT SAVED SESSIONS TO RESTORE</span>
            </div>
            <div style={{ fontSize: '11.5px', color: 'var(--text-muted)', marginTop: '3px' }}>
              Uncheck any heavy or crashed session you want to skip. Pinned AI conversations resume automatically.
            </div>
          </div>
          <button type="button" className="ghost-btn" style={{ padding: '0 6px' }} onClick={onClose}>
            <Icon name="close" size={14} />
          </button>
        </div>

        <div style={{ padding: '12px 16px 8px', display: 'flex', gap: '8px', alignItems: 'center', flexWrap: 'wrap' }}>
          <input
            type="text"
            className="ld-text-input"
            style={{ flex: '1 1 200px', height: '32px', fontSize: '12px' }}
            placeholder="Filter saved sessions, agent, or folder..."
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
          <button type="button" className="subbar-util-btn" style={{ height: '32px' }} onClick={selectAllVisible}>
            SELECT ALL
          </button>
          <button type="button" className="subbar-util-btn" style={{ height: '32px' }} onClick={clearSelection}>
            CLEAR
          </button>
        </div>

        <div
          style={{
            flex: 1,
            minHeight: 0,
            overflowY: 'auto',
            padding: '4px 16px 12px',
            display: 'flex',
            flexDirection: 'column',
            gap: '6px',
          }}
        >
          {loading && (
            <div style={{ padding: '18px', fontFamily: 'var(--font-mono)', fontSize: '12px', color: 'var(--text-muted)' }}>
              Inspecting saved snapshot...
            </div>
          )}
          {!loading && error && (
            <div style={{ padding: '14px', borderRadius: '8px', border: '1px solid #ef4444', color: '#fca5a5', fontSize: '12px' }}>
              {error}
            </div>
          )}
          {!loading && !error && filteredSessions.length === 0 && (
            <div style={{ padding: '18px', fontFamily: 'var(--font-mono)', fontSize: '12px', color: 'var(--text-muted)' }}>
              No saved sessions match your filter.
            </div>
          )}
          {!loading &&
            !error &&
            filteredSessions.map((item) => {
              const checked = selectedSet.has(item.session_name);
              const agentsLabel =
                Array.isArray(item.agents) && item.agents.length > 0
                  ? item.agents.map((a) => a.toUpperCase()).join(' + ')
                  : 'SHELL';
              return (
                <label
                  key={item.session_name}
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    justifyContent: 'space-between',
                    gap: '10px',
                    padding: '9px 12px',
                    borderRadius: '9px',
                    cursor: 'pointer',
                    background: checked ? 'rgba(var(--accent-rgb), 0.08)' : 'var(--bg-input)',
                    border: checked ? '1px solid rgba(var(--accent-rgb), 0.42)' : '1px solid var(--border-hairline)',
                  }}
                >
                  <div style={{ display: 'flex', alignItems: 'center', gap: '10px', minWidth: 0 }}>
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={() => toggleSession(item.session_name)}
                    />
                    <div style={{ minWidth: 0 }}>
                      <div style={{ display: 'flex', alignItems: 'center', gap: '7px', flexWrap: 'wrap' }}>
                        <span style={{ fontFamily: 'var(--font-mono)', fontSize: '12.5px', fontWeight: 700 }}>
                          {item.session_name}
                        </span>
                        <span className="mono-kbd" style={{ fontSize: '9.5px' }}>
                          {agentsLabel}
                        </span>
                        {item.exact_pane_count > 0 && (
                          <span
                            style={{
                              fontFamily: 'var(--font-mono)',
                              fontSize: '9.5px',
                              color: 'var(--accent)',
                              padding: '1px 5px',
                              borderRadius: '4px',
                              border: '1px solid rgba(var(--accent-rgb), 0.35)',
                            }}
                          >
                            EXACT ID ✓
                          </span>
                        )}
                        {item.active && (
                          <span style={{ fontFamily: 'var(--font-mono)', fontSize: '9.5px', color: '#38bdf8' }}>
                            ALREADY OPEN
                          </span>
                        )}
                      </div>
                      <div
                        style={{
                          fontSize: '10.5px',
                          color: 'var(--text-muted)',
                          fontFamily: 'var(--font-mono)',
                          overflow: 'hidden',
                          textOverflow: 'ellipsis',
                          whiteSpace: 'nowrap',
                          marginTop: '2px',
                        }}
                      >
                        {item.pane_count} pane(s) · {item.cwd || '~'}
                      </div>
                    </div>
                  </div>
                </label>
              );
            })}
        </div>

        <div
          style={{
            padding: '12px 16px',
            borderTop: '1px solid var(--border-hairline)',
            display: 'flex',
            justifyContent: 'space-between',
            alignItems: 'center',
            gap: '8px',
            flexWrap: 'wrap',
          }}
        >
          <span style={{ fontFamily: 'var(--font-mono)', fontSize: '11px', color: 'var(--text-muted)' }}>
            {selectedList.length} of {allSessions.length} session(s) selected
          </span>
          <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
            <button type="button" className="ghost-btn" onClick={onClose} disabled={busy}>
              CANCEL
            </button>
            {onRestoreAll && allSessions.length > 0 && (
              <button
                type="button"
                className="subbar-util-btn"
                onClick={() => onRestoreAll()}
                disabled={busy}
              >
                RESTORE ALL ({allSessions.length})
              </button>
            )}
            <button
              type="button"
              className="neon-cta-btn"
              disabled={busy || selectedList.length === 0}
              onClick={() => onRestoreSelected?.(selectedList)}
            >
              <Icon name="refresh" size={13} />
              <span>{busy ? 'RESTORING...' : `RESTORE SELECTED (${selectedList.length})`}</span>
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
