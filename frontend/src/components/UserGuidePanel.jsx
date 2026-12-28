import { useEffect, useMemo, useRef, useState } from 'react';
import Icon from './Icons';
import {
  GUIDE_CATEGORIES,
  USER_GUIDE_SECTIONS,
  USER_GUIDE_SHORTCUTS,
  resolveGuideAssetUrl,
  searchUserGuide,
} from '../userGuideData';

function highlightMatches(text, query) {
  const clean = String(text || '');
  const tokens = String(query || '')
    .trim()
    .split(/\s+/)
    .filter((t) => t.length >= 2);
  if (!tokens.length || !clean) return clean;
  const escaped = tokens.map((t) => t.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'));
  const re = new RegExp(`(${escaped.join('|')})`, 'gi');
  const parts = clean.split(re);
  if (parts.length <= 1) return clean;
  return parts.map((part, idx) =>
    idx % 2 === 1 ? (
      <mark key={idx} className="guide-mark">
        {part}
      </mark>
    ) : (
      part
    )
  );
}

export default function UserGuidePanel({
  isExpanded = false,
  onToggleExpand,
  onLightboxChange,
}) {
  const [query, setQuery] = useState('');
  const [category, setCategory] = useState('all');
  const [selectedSectionId, setSelectedSectionId] = useState(USER_GUIDE_SECTIONS[0].id);
  const [lightboxShot, setLightboxShot] = useState(null);
  const contentRef = useRef(null);
  const searchInputRef = useRef(null);

  const results = useMemo(
    () => searchUserGuide(USER_GUIDE_SECTIONS, query, category),
    [query, category]
  );

  const isSearching = Boolean(query.trim());

  const activeResult = useMemo(() => {
    if (results.length === 0) return null;
    return results.find((r) => r.section.id === selectedSectionId) || results[0];
  }, [results, selectedSectionId]);

  const activeIdx = useMemo(() => {
    if (!activeResult) return -1;
    return results.findIndex((r) => r.section.id === activeResult.section.id);
  }, [results, activeResult]);

  useEffect(() => {
    onLightboxChange?.(Boolean(lightboxShot));
  }, [lightboxShot, onLightboxChange]);

  useEffect(() => {
    if (!lightboxShot) return undefined;
    const onKey = (ev) => {
      if (ev.key === 'Escape') {
        ev.preventDefault();
        ev.stopPropagation();
        setLightboxShot(null);
      }
    };
    window.addEventListener('keydown', onKey, true);
    return () => window.removeEventListener('keydown', onKey, true);
  }, [lightboxShot]);

  const selectChapter = (sectionId) => {
    setSelectedSectionId(sectionId);
    if (contentRef.current) {
      contentRef.current.scrollTop = 0;
    }
  };

  const renderSectionArticle = (entry, compactSearchMode = false) => {
    const { section, matchedControls } = entry;
    const matchedControlNames = new Set((matchedControls || []).map((c) => c.control));
    const showShortcutsTable = section.id === 'shortcuts-and-troubleshooting';

    return (
      <article key={section.id} className="guide-article">
        <div className="guide-article-head">
          <div className="guide-article-eyebrow">
            <span className="guide-chapter-num">CHAPTER {section.number}</span>
            {section.badge && <span className="guide-badge">{section.badge}</span>}
          </div>
          <h2 className="guide-article-title">{highlightMatches(section.title, query)}</h2>
          <p className="guide-article-subtitle">{highlightMatches(section.subtitle, query)}</p>
          <p className="guide-article-summary">{highlightMatches(section.summary, query)}</p>
        </div>

        {section.screenshot && (
          <figure className="guide-shot-card">
            <button
              type="button"
              className="guide-shot-btn"
              onClick={() => setLightboxShot(section.screenshot)}
              title="Click to inspect full-size screenshot"
            >
              <img
                src={resolveGuideAssetUrl(section.screenshot.src)}
                alt={section.screenshot.alt}
                className="guide-shot-img"
                loading="lazy"
              />
              <span className="guide-shot-zoom-pill">
                <Icon name="search" size={11} />
                <span>CLICK TO ZOOM</span>
              </span>
            </button>
            <figcaption className="guide-shot-caption">
              <div className="guide-shot-caption-text">
                {highlightMatches(section.screenshot.caption, query)}
              </div>
              {Array.isArray(section.screenshot.callouts) && section.screenshot.callouts.length > 0 && (
                <ul className="guide-callout-list">
                  {section.screenshot.callouts.map((c, idx) => (
                    <li key={idx}>{highlightMatches(c, query)}</li>
                  ))}
                </ul>
              )}
            </figcaption>
          </figure>
        )}

        {showShortcutsTable && (
          <section className="guide-block">
            <h3 className="guide-block-heading">Keyboard &amp; Mouse Shortcuts</h3>
            <div className="guide-table-wrap">
              <table className="guide-table">
                <thead>
                  <tr>
                    <th>Shortcut</th>
                    <th>Context</th>
                    <th>Action</th>
                  </tr>
                </thead>
                <tbody>
                  {USER_GUIDE_SHORTCUTS.map((sc) => (
                    <tr key={`${sc.keys}-${sc.scope}`}>
                      <td>
                        <kbd className="guide-kbd">{highlightMatches(sc.keys, query)}</kbd>
                      </td>
                      <td className="guide-cell-muted">{highlightMatches(sc.scope, query)}</td>
                      <td>{highlightMatches(sc.action, query)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        )}

        {Array.isArray(section.controls) && section.controls.length > 0 && (
          <section className="guide-block">
            <h3 className="guide-block-heading">
              {showShortcutsTable ? 'Common Troubleshooting' : 'Controls & Actions Reference'}
            </h3>
            <div className="guide-table-wrap">
              <table className="guide-table">
                <thead>
                  <tr>
                    <th>{showShortcutsTable ? 'Symptom' : 'Control / Button'}</th>
                    <th>{showShortcutsTable ? 'Area' : 'Location'}</th>
                    <th>{showShortcutsTable ? 'Resolution' : 'What It Does'}</th>
                  </tr>
                </thead>
                <tbody>
                  {section.controls.map((item) => {
                    const isHit = isSearching && matchedControlNames.has(item.control);
                    return (
                      <tr key={item.control} className={isHit ? 'is-search-hit' : ''}>
                        <td className="guide-cell-control">{highlightMatches(item.control, query)}</td>
                        <td className="guide-cell-muted">{highlightMatches(item.location, query)}</td>
                        <td>{highlightMatches(item.behavior, query)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </section>
        )}

        {!compactSearchMode && Array.isArray(section.workflows) && section.workflows.length > 0 && (
          <section className="guide-block">
            <h3 className="guide-block-heading">Recommended Workflows</h3>
            <ol className="guide-steps-list">
              {section.workflows.map((step, idx) => (
                <li key={idx}>{highlightMatches(step, query)}</li>
              ))}
            </ol>
          </section>
        )}

        {!compactSearchMode && Array.isArray(section.tips) && section.tips.length > 0 && (
          <section className="guide-tip-box">
            <div className="guide-tip-title">OPERATIONAL NOTES &amp; PRO TIPS</div>
            <ul className="guide-tip-list">
              {section.tips.map((tip, idx) => (
                <li key={idx}>{highlightMatches(tip, query)}</li>
              ))}
            </ul>
          </section>
        )}
      </article>
    );
  };

  return (
    <div className="guide-root">
      {/* Top Search & Category Bar */}
      <div className="guide-toolbar">
        <div className="guide-search-row">
          <div className="guide-search-box">
            <Icon name="search" size={14} />
            <input
              ref={searchInputRef}
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search buttons, features, shortcuts, or workflows (e.g., pin tab, eraser, co-pilot, 3fa)..."
              className="guide-search-input"
              aria-label="Search User Guide"
            />
            {query && (
              <button
                type="button"
                className="guide-search-clear"
                onClick={() => {
                  setQuery('');
                  searchInputRef.current?.focus();
                }}
                aria-label="Clear search"
                title="Clear search"
              >
                <Icon name="close" size={12} />
              </button>
            )}
          </div>

          <span className="guide-match-count">
            {results.length} / {USER_GUIDE_SECTIONS.length} CHAPTERS
          </span>

          {onToggleExpand && (
            <button
              type="button"
              className={`fav-chip ${isExpanded ? 'active' : ''}`}
              onClick={onToggleExpand}
              title={isExpanded ? 'Return to standard Settings width' : 'Expand User Guide to full viewport'}
            >
              <span>{isExpanded ? 'COMPACT VIEW' : 'FULL VIEW'}</span>
            </button>
          )}
        </div>

        <div className="guide-cat-row" role="tablist" aria-label="User Guide Categories">
          {GUIDE_CATEGORIES.map((cat) => (
            <button
              key={cat.id}
              type="button"
              role="tab"
              aria-selected={category === cat.id}
              className={`fav-chip ${category === cat.id ? 'active' : ''}`}
              onClick={() => setCategory(cat.id)}
            >
              {cat.label}
            </button>
          ))}
        </div>
      </div>

      {/* Main Two-Column Handbook Layout */}
      <div className="guide-layout">
        <nav className="guide-toc" aria-label="User Guide Chapters">
          {results.length === 0 ? (
            <div className="guide-toc-empty">No matching chapters</div>
          ) : (
            results.map(({ section }) => {
              const isSelected = activeResult?.section.id === section.id;
              return (
                <button
                  key={section.id}
                  type="button"
                  className={`guide-toc-item ${isSelected ? 'active' : ''}`}
                  onClick={() => selectChapter(section.id)}
                >
                  <span className="guide-toc-num">{section.number}</span>
                  <span className="guide-toc-title">{section.title}</span>
                  {section.badge && (section.badge === 'NEW' || section.badge === 'UPDATED') && (
                    <span className="guide-toc-tag">{section.badge}</span>
                  )}
                </button>
              );
            })
          )}
        </nav>

        <div className="guide-content" ref={contentRef}>
          {results.length === 0 ? (
            <div className="guide-empty-state">
              <div className="guide-empty-title">No guide sections match &ldquo;{query}&rdquo;</div>
              <div className="guide-empty-sub">
                Try broader terms like <code>pin</code>, <code>image</code>, <code>co-pilot</code>,{' '}
                <code>shortcuts</code>, <code>resurrect</code>, or <code>passkey</code>.
              </div>
              <button
                type="button"
                className="fav-chip active"
                onClick={() => {
                  setQuery('');
                  setCategory('all');
                }}
              >
                Reset Search &amp; Filters
              </button>
            </div>
          ) : (
            <>
              {activeResult && renderSectionArticle(activeResult, false)}

              {results.length > 1 && (
                <div className="guide-pager">
                  <button
                    type="button"
                    className="fav-chip"
                    disabled={activeIdx <= 0}
                    onClick={() => activeIdx > 0 && selectChapter(results[activeIdx - 1].section.id)}
                  >
                    ← {activeIdx > 0 ? results[activeIdx - 1].section.title : 'Previous'}
                  </button>
                  <button
                    type="button"
                    className="fav-chip"
                    disabled={activeIdx < 0 || activeIdx >= results.length - 1}
                    onClick={() =>
                      activeIdx >= 0 &&
                      activeIdx < results.length - 1 &&
                      selectChapter(results[activeIdx + 1].section.id)
                    }
                  >
                    {activeIdx >= 0 && activeIdx < results.length - 1
                      ? results[activeIdx + 1].section.title
                      : 'Next'}{' '}
                    →
                  </button>
                </div>
              )}
            </>
          )}
        </div>
      </div>

      {/* Full-Size Screenshot Lightbox */}
      {lightboxShot && (
        <div
          className="guide-lightbox-backdrop"
          role="dialog"
          aria-modal="true"
          aria-label={lightboxShot.alt}
          onClick={() => setLightboxShot(null)}
        >
          <div className="guide-lightbox-card" onClick={(e) => e.stopPropagation()}>
            <div className="guide-lightbox-header">
              <span>{lightboxShot.alt}</span>
              <button
                type="button"
                className="ghost-btn"
                onClick={() => setLightboxShot(null)}
                title="Close preview (Esc)"
              >
                <Icon name="close" size={16} />
              </button>
            </div>
            <div className="guide-lightbox-stage">
              <img
                src={resolveGuideAssetUrl(lightboxShot.src)}
                alt={lightboxShot.alt}
                className="guide-lightbox-img"
              />
            </div>
            {lightboxShot.caption && (
              <div className="guide-lightbox-caption">{lightboxShot.caption}</div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
