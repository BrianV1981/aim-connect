import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

import {
  DEFAULT_INLINE_MARKDOWN_MAX_CHARS,
  DEFAULT_MARKDOWN_MAX_CHARS,
  parseMarkdownBlocks,
  parseMarkdownDocument,
  tokenizeInlineMarkdown,
  tokenizeInlineMarkdownWithMeta,
} from './markdownParser.js';

const __dirname = path.dirname(fileURLToPath(import.meta.url));

test('parseMarkdownDocument parses 150KB+ documents completely without 64KB silent truncation (#402)', () => {
  assert.ok(DEFAULT_MARKDOWN_MAX_CHARS >= 1024 * 1024, 'Default limit must support at least 1 MB');
  assert.ok(DEFAULT_INLINE_MARKDOWN_MAX_CHARS >= 64000, 'Inline cap must be >= 64,000 chars');

  const section =
    '### Lineage Entry\n\n' +
    'This is a **rich markdown** paragraph with `inline_code()` and [docs](README.md) repeated for realistic sizing.\n\n';
  const sections = [];
  while (sections.join('').length < 150000) {
    sections.push(section);
  }
  const tailMarker = '## Final Lineage #6 — Track 10 Complete';
  const bigDoc = `${sections.join('')}\n${tailMarker}\n`;

  const result = parseMarkdownDocument(bigDoc);
  assert.equal(result.truncated, false);
  assert.equal(result.blockTruncated, false);
  assert.equal(result.inlineTruncated, false);
  assert.equal(result.shownChars, result.totalChars);
  assert.ok(result.totalChars > 150000);
  const lastBlock = result.blocks[result.blocks.length - 1];
  assert.deepEqual(lastBlock, {
    type: 'heading',
    level: 2,
    text: 'Final Lineage #6 — Track 10 Complete',
  });

  // Backward-compatible parseMarkdownBlocks also handles > 64,000 chars
  const legacyBlocks = parseMarkdownBlocks(bigDoc);
  assert.equal(legacyBlocks.length, result.blocks.length);
});

test('parseMarkdownDocument reports block-level truncation metadata cleanly without silent loss (#402)', () => {
  const lines = Array.from({ length: 120 }, (_, idx) => `Line ${idx + 1}: **item** value ${idx + 1}`);
  const doc = lines.join('\n');

  const result = parseMarkdownDocument(doc, { maxChars: 900 });
  assert.equal(result.truncated, true);
  assert.equal(result.blockTruncated, true);
  assert.equal(result.inlineTruncated, false);
  assert.equal(result.totalChars, doc.length);
  assert.ok(result.shownChars > 0 && result.shownChars <= 900);
  assert.ok(result.blocks.length > 0);
  // Cuts cleanly on a line boundary rather than mid-word when newlines exist nearby
  const lastLine = result.blocks[result.blocks.length - 1].lines.slice(-1)[0];
  assert.match(lastLine, /^Line \d+: \*\*item\*\* value \d+$/);
});

test('tokenizeInlineMarkdownWithMeta and parseMarkdownDocument flag inline cap truncation (#402)', () => {
  const longInline = 'word '.repeat(2000); // 10,000 chars on one paragraph line
  const inlineRes = tokenizeInlineMarkdownWithMeta(longInline, 0, { maxChars: 1200 });
  assert.equal(inlineRes.truncated, true);
  assert.equal(inlineRes.shownChars, 1200);
  assert.equal(inlineRes.totalChars, longInline.length);
  assert.ok(inlineRes.tokens.length > 0);

  // Backward-compatible tokenizeInlineMarkdown still returns an array
  const legacyTokens = tokenizeInlineMarkdown('**ok**');
  assert.ok(Array.isArray(legacyTokens));

  const docRes = parseMarkdownDocument(longInline, {
    maxChars: 100000,
    maxInlineChars: 1200,
  });
  assert.equal(docRes.truncated, true);
  assert.equal(docRes.blockTruncated, false);
  assert.equal(docRes.inlineTruncated, true);
  assert.equal(docRes.totalChars, longInline.length);
  assert.equal(docRes.shownChars, 1200);
});

test('MarkdownBody and FileExplorer wire progressive chunks, truncation banner, Show More, and EDIT CODE (#402)', () => {
  const mdBody = fs.readFileSync(path.join(__dirname, 'components', 'MarkdownBody.jsx'), 'utf8');
  const explorer = fs.readFileSync(path.join(__dirname, 'components', 'FileExplorer.jsx'), 'utf8');

  assert.match(mdBody, /parseMarkdownDocument/);
  assert.match(mdBody, /Preview truncated at/);
  assert.match(mdBody, /Show More/);
  assert.match(mdBody, /onSwitchToCode/);
  assert.match(mdBody, /EDIT CODE/);
  assert.match(mdBody, /IntersectionObserver/);

  assert.match(explorer, /onSwitchToCode=\{\(\) => setMdViewMode\('code'\)\}/);
});
