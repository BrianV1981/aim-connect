import { useEffect, useRef } from 'react';

export const loader = {
  config() {},
};

export function DiffEditor({ original = '', modified = '', options = {} }) {
  const origLines = String(original || '').split('\n');
  const modLines = String(modified || '').split('\n');
  const fontSize = options?.fontSize || 13;

  return (
    <div
      style={{
        display: 'grid',
        gridTemplateColumns: options?.renderSideBySide === false ? '1fr' : '1fr 1fr',
        gap: '1px',
        height: '100%',
        width: '100%',
        background: 'var(--border-hairline)',
        fontFamily: 'var(--font-mono)',
        fontSize: `${fontSize}px`,
        overflow: 'auto',
      }}
    >
      <pre
        style={{
          margin: 0,
          padding: '12px',
          background: '#090d11',
          color: '#fca5a5',
          overflow: 'auto',
          whiteSpace: options?.wordWrap === 'on' ? 'pre-wrap' : 'pre',
        }}
      >
        {origLines.map((ln, i) => `${String(i + 1).padStart(3, ' ')} │ ${ln}`).join('\n')}
      </pre>
      <pre
        style={{
          margin: 0,
          padding: '12px',
          background: '#06110c',
          color: '#86efac',
          overflow: 'auto',
          whiteSpace: options?.wordWrap === 'on' ? 'pre-wrap' : 'pre',
        }}
      >
        {modLines.map((ln, i) => `${String(i + 1).padStart(3, ' ')} │ ${ln}`).join('\n')}
      </pre>
    </div>
  );
}

export default function Editor({ value = '', onChange, onMount, options = {} }) {
  const taRef = useRef(null);
  const disposeCbsRef = useRef([]);

  useEffect(() => {
    const el = taRef.current;
    if (!el || !onMount) return undefined;
    const facade = {
      hasTextFocus: () => typeof document !== 'undefined' && document.activeElement === el,
      focus: () => el.focus(),
      revealLineInCenter: () => {},
      setPosition: () => {},
      trigger: (_src, cmd, payload) => {
        if (cmd === 'type' && payload?.text) {
          const next = `${el.value}${payload.text}`;
          onChange?.(next);
        } else if (cmd === 'deleteLeft') {
          onChange?.(el.value.slice(0, -1));
        }
      },
      onDidDispose: (cb) => {
        if (typeof cb === 'function') disposeCbsRef.current.push(cb);
      },
    };
    onMount(facade);
    return () => {
      disposeCbsRef.current.forEach((fn) => {
        try {
          fn();
        } catch {}
      });
      disposeCbsRef.current = [];
    };
  }, [onMount, onChange]);

  return (
    <textarea
      ref={taRef}
      value={value}
      onChange={(e) => onChange?.(e.target.value)}
      spellCheck={false}
      style={{
        width: '100%',
        height: '100%',
        border: 'none',
        outline: 'none',
        resize: 'none',
        padding: '14px 16px',
        background: '#070b0f',
        color: '#e2e8f0',
        fontFamily: 'var(--font-mono)',
        fontSize: `${options?.fontSize || 13}px`,
        lineHeight: 1.55,
        whiteSpace: options?.wordWrap === 'off' ? 'pre' : 'pre-wrap',
      }}
    />
  );
}
