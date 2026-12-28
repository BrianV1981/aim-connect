import { Component } from 'react';
import { reportClientError, sanitizeCrashPayload } from '../crashReporter.js';

export default class ErrorBoundary extends Component {
  constructor(props) {
    super(props);
    this.state = {
      hasError: false,
      error: null,
      componentStack: '',
      copied: false,
      showDetails: false,
    };
  }

  static getDerivedStateFromError(error) {
    return { hasError: true, error };
  }

  componentDidCatch(error, errorInfo) {
    const componentStack = errorInfo?.componentStack || '';
    this.setState({ componentStack });
    void reportClientError({
      source: 'ErrorBoundary',
      message: error?.message || String(error || 'React render crash'),
      stack: error?.stack || '',
      component_stack: componentStack,
    });
  }

  handleReload = () => {
    window.location.reload();
  };

  handleRecover = () => {
    this.setState({
      hasError: false,
      error: null,
      componentStack: '',
      copied: false,
      showDetails: false,
    });
  };

  handleCopyReport = async () => {
    const { error, componentStack } = this.state;
    const report = sanitizeCrashPayload({
      source: 'ErrorBoundary',
      message: error?.message || String(error || 'React render crash'),
      stack: error?.stack || '',
      component_stack: componentStack,
    });
    const text = JSON.stringify({ ...report, ts: new Date().toISOString() }, null, 2);
    try {
      if (navigator?.clipboard?.writeText) {
        await navigator.clipboard.writeText(text);
        this.setState({ copied: true });
        setTimeout(() => this.setState({ copied: false }), 2500);
      }
    } catch {
      // Clipboard unavailable
    }
  };

  render() {
    if (!this.state.hasError) {
      return this.props.children;
    }

    const { error, componentStack, copied, showDetails } = this.state;
    const message = error?.message || String(error || 'An unexpected UI error occurred.');
    const stack = error?.stack || '';

    return (
      <div
        role="alert"
        style={{
          minHeight: '100vh',
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          padding: '24px',
          background: '#0a0e17',
          color: '#e2e8f0',
          fontFamily: 'system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif',
        }}
      >
        <div
          style={{
            width: '100%',
            maxWidth: '640px',
            background: '#111827',
            border: '1px solid rgba(239, 68, 68, 0.45)',
            borderRadius: '12px',
            padding: '24px',
            boxShadow: '0 20px 50px rgba(0, 0, 0, 0.5)',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: '10px', marginBottom: '12px' }}>
            <span
              style={{
                display: 'inline-block',
                width: '10px',
                height: '10px',
                borderRadius: '999px',
                background: '#ef4444',
                boxShadow: '0 0 10px rgba(239, 68, 68, 0.8)',
              }}
            />
            <h2 style={{ margin: 0, fontSize: '18px', fontWeight: 700, letterSpacing: '0.02em' }}>
              AIM-Connect Interface Error Caught
            </h2>
          </div>

          <p style={{ margin: '0 0 14px', fontSize: '14px', color: '#94a3b8', lineHeight: 1.5 }}>
            A rendering error was caught and logged to the backend diagnostics log. Your tmux sessions and
            running agents are unaffected.
          </p>

          <div
            style={{
              background: '#090d16',
              border: '1px solid rgba(148, 163, 184, 0.2)',
              borderRadius: '8px',
              padding: '12px 14px',
              fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace',
              fontSize: '13px',
              color: '#fca5a5',
              marginBottom: '16px',
              wordBreak: 'break-word',
            }}
          >
            {message}
          </div>

          <div style={{ display: 'flex', flexWrap: 'wrap', gap: '10px', marginBottom: showDetails ? '14px' : 0 }}>
            <button
              type="button"
              onClick={this.handleReload}
              style={{
                padding: '9px 16px',
                borderRadius: '8px',
                border: 'none',
                background: '#38bdf8',
                color: '#082f49',
                fontWeight: 700,
                fontSize: '13px',
                cursor: 'pointer',
              }}
            >
              Reload Workspace
            </button>
            <button
              type="button"
              onClick={this.handleRecover}
              style={{
                padding: '9px 16px',
                borderRadius: '8px',
                border: '1px solid rgba(148, 163, 184, 0.3)',
                background: 'transparent',
                color: '#e2e8f0',
                fontWeight: 600,
                fontSize: '13px',
                cursor: 'pointer',
              }}
            >
              Try Recover
            </button>
            <button
              type="button"
              onClick={this.handleCopyReport}
              style={{
                padding: '9px 16px',
                borderRadius: '8px',
                border: '1px solid rgba(148, 163, 184, 0.3)',
                background: 'transparent',
                color: '#e2e8f0',
                fontWeight: 600,
                fontSize: '13px',
                cursor: 'pointer',
              }}
            >
              {copied ? 'Copied Crash Report' : 'Copy Crash Report'}
            </button>
            {(stack || componentStack) && (
              <button
                type="button"
                onClick={() => this.setState((prev) => ({ showDetails: !prev.showDetails }))}
                style={{
                  padding: '9px 14px',
                  borderRadius: '8px',
                  border: 'none',
                  background: 'transparent',
                  color: '#94a3b8',
                  fontSize: '12px',
                  cursor: 'pointer',
                  marginLeft: 'auto',
                }}
              >
                {showDetails ? 'Hide Stack' : 'Show Stack'}
              </button>
            )}
          </div>

          {showDetails && (stack || componentStack) && (
            <pre
              style={{
                margin: 0,
                padding: '12px',
                maxHeight: '240px',
                overflow: 'auto',
                background: '#050810',
                border: '1px solid rgba(148, 163, 184, 0.18)',
                borderRadius: '8px',
                fontSize: '11px',
                lineHeight: 1.45,
                color: '#cbd5e1',
                whiteSpace: 'pre-wrap',
                wordBreak: 'break-word',
              }}
            >
              {[stack, componentStack].filter(Boolean).join('\n\n')}
            </pre>
          )}
        </div>
      </div>
    );
  }
}
