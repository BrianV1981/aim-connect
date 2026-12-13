// Cloudflare Email Routing Edge Worker -> HMAC-SHA256 Webhook (#378).
// Routes `*@agents.<domain>` inbound messages over Cloudflare Tunnel to
// `POST /api/joshua/inbound-email` with zero open TCP port 25 on the origin VPS.

export const MAX_RAW_EMAIL_BYTES = 5 * 1024 * 1024; // 5 MB ceiling
export const MAX_TEXT_BODY_CHARS = 32_000;

const BLOCKED_ATTACHMENT_EXT_RE =
  /\.(?:exe|bat|cmd|com|msi|msp|scr|ps1|psm1|vbs|vbe|js|jse|wsf|wsh|jar|zip|rar|7z|tar|gz|tgz|bz2|xz|iso|dmg|pkg|apk|sh|bash|csh|ksh|dll|so|dylib|elf|bin)$/i;

function toHex(uint8) {
  let out = '';
  for (let i = 0; i < uint8.length; i += 1) {
    out += uint8[i].toString(16).padStart(2, '0');
  }
  return out;
}

async function sha256Hex(bytes) {
  const digest = await crypto.subtle.digest('SHA-256', bytes);
  return toHex(new Uint8Array(digest));
}

async function hmacSha256Hex(secret, messageText) {
  const enc = new TextEncoder();
  const key = await crypto.subtle.importKey(
    'raw',
    enc.encode(secret),
    { name: 'HMAC', hash: 'SHA-256' },
    false,
    ['sign']
  );
  const sig = await crypto.subtle.sign('HMAC', key, enc.encode(messageText));
  return toHex(new Uint8Array(sig));
}

async function readBoundedRawStream(stream, maxBytes) {
  if (!stream || typeof stream.getReader !== 'function') {
    return new Uint8Array(0);
  }
  const reader = stream.getReader();
  const chunks = [];
  let total = 0;
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    const chunk = value instanceof Uint8Array ? value : new Uint8Array(value);
    total += chunk.byteLength;
    if (total > maxBytes) {
      try {
        await reader.cancel();
      } catch {
        // ignore cancel error
      }
      throw new Error('RAW_SIZE_LIMIT_EXCEEDED');
    }
    chunks.push(chunk);
  }
  const combined = new Uint8Array(total);
  let offset = 0;
  for (const c of chunks) {
    combined.set(c, offset);
    offset += c.byteLength;
  }
  return combined;
}

function stripHtmlTags(html = '') {
  return String(html || '')
    .replace(/<style[\s\S]*?<\/style>/gi, ' ')
    .replace(/<script[\s\S]*?<\/script>/gi, ' ')
    .replace(/<br\s*\/?>/gi, '\n')
    .replace(/<\/(?:p|div|li|tr|h[1-6])>/gi, '\n')
    .replace(/<[^>]+>/g, ' ')
    .replace(/[ \t]+/g, ' ')
    .replace(/\n{3,}/g, '\n\n')
    .trim();
}

function fallbackParseRfc5322Text(rawBytes) {
  const rawStr = new TextDecoder('utf-8', { fatal: false }).decode(rawBytes);
  const sepMatch = /\r?\n\r?\n/.exec(rawStr);
  const body = sepMatch ? rawStr.slice(sepMatch.index + sepMatch[0].length) : '';
  return {
    text: body.trim(),
    html: '',
    attachments: [],
  };
}

async function defaultMimeParser(rawBytes) {
  try {
    const mod = await import('postal-mime');
    const PostalMime = mod.default || mod.PostalMime || mod;
    return await PostalMime.parse(rawBytes);
  } catch {
    return fallbackParseRfc5322Text(rawBytes);
  }
}

function getHeader(headers, name) {
  if (!headers) return '';
  if (typeof headers.get === 'function') {
    return String(headers.get(name) || headers.get(name.toLowerCase()) || '').trim();
  }
  const target = name.toLowerCase();
  for (const [k, v] of Object.entries(headers)) {
    if (String(k).toLowerCase() === target) return String(v || '').trim();
  }
  return '';
}

function extractTopmostAuthenticationResults(rawBytes, headers) {
  // Prefer the topmost Authentication-Results header prepended by Cloudflare MX
  // so untrusted upstream headers earlier in transit cannot shadow edge results.
  if (rawBytes && rawBytes.byteLength > 0) {
    const headPreview = new TextDecoder('utf-8', { fatal: false }).decode(
      rawBytes.subarray(0, Math.min(rawBytes.byteLength, 32_768))
    );
    const headerBlock = headPreview.split(/\r?\n\r?\n/)[0] || '';
    const unfolded = headerBlock.replace(/\r?\n[ \t]+/g, ' ');
    for (const line of unfolded.split(/\r?\n/)) {
      if (/^authentication-results\s*:/i.test(line)) {
        return line.replace(/^authentication-results\s*:\s*/i, '').trim();
      }
    }
  }
  return getHeader(headers, 'authentication-results');
}

export async function processInboundEmailMessage(message, env, deps = {}) {
  const secret = String(env?.AIM_INBOUND_EMAIL_WEBHOOK_SECRET || '').trim();
  const webhookUrl = String(env?.AIM_INBOUND_WEBHOOK_URL || '').trim();
  if (!secret || !webhookUrl) {
    throw new Error('Missing AIM_INBOUND_EMAIL_WEBHOOK_SECRET or AIM_INBOUND_WEBHOOK_URL');
  }

  const declaredSize = Number(message?.rawSize || 0);
  if (declaredSize > MAX_RAW_EMAIL_BYTES) {
    message?.setReject?.('Message exceeds 5 MB limit.');
    return { rejected: true, reason: 'size_limit' };
  }

  let rawBytes;
  try {
    rawBytes = await readBoundedRawStream(message?.raw, MAX_RAW_EMAIL_BYTES);
  } catch (err) {
    if (String(err?.message || '').includes('RAW_SIZE_LIMIT_EXCEEDED')) {
      message?.setReject?.('Message exceeds 5 MB limit.');
      return { rejected: true, reason: 'size_limit' };
    }
    throw err;
  }

  const mimeParser = deps.mimeParser || defaultMimeParser;
  const fetchImpl = deps.fetchImpl || fetch;
  const parsed = await mimeParser(rawBytes);

  const attachmentsMeta = Array.isArray(parsed?.attachments)
    ? parsed.attachments.map((att) => {
        const filename = String(att?.filename || 'unnamed').slice(0, 180);
        const mimeType = String(att?.mimeType || 'application/octet-stream').slice(0, 120);
        const size = att?.content?.byteLength ?? att?.content?.length ?? 0;
        const unsafeExt = BLOCKED_ATTACHMENT_EXT_RE.test(filename);
        return {
          filename,
          mimeType,
          size,
          dropped: true,
          blocked_executable_or_archive: unsafeExt,
        };
      })
    : [];

  const rawText = String(parsed?.text || '').trim() || stripHtmlTags(parsed?.html || '');
  const textBody = rawText.slice(0, MAX_TEXT_BODY_CHARS);
  const messageSha256 = await sha256Hex(rawBytes);
  const authResults = extractTopmostAuthenticationResults(rawBytes, message?.headers);

  const payload = {
    message_sha256: messageSha256,
    envelope_from: String(message?.from || '').trim(),
    envelope_to: String(message?.to || '').trim(),
    authentication_results: authResults.slice(0, 2000),
    headers: {
      from: getHeader(message?.headers, 'from'),
      to: getHeader(message?.headers, 'to'),
      'reply-to': getHeader(message?.headers, 'reply-to'),
      subject: (getHeader(message?.headers, 'subject') || String(parsed?.subject || '')).slice(0, 300),
      'message-id': (getHeader(message?.headers, 'message-id') || String(parsed?.messageId || '')).slice(0, 300),
      'in-reply-to': getHeader(message?.headers, 'in-reply-to').slice(0, 300),
      references: getHeader(message?.headers, 'references').slice(0, 1500),
      'auto-submitted': getHeader(message?.headers, 'auto-submitted').slice(0, 120),
      precedence: getHeader(message?.headers, 'precedence').slice(0, 120),
      'x-auto-response-suppress': getHeader(message?.headers, 'x-auto-response-suppress').slice(0, 120),
    },
    text_body: textBody,
    attachments: attachmentsMeta,
  };

  const rawJsonBody = JSON.stringify(payload);
  const ts = String(Math.floor(Date.now() / 1000));
  const sigHex = await hmacSha256Hex(secret, `${ts}.${rawJsonBody}`);

  const resp = await fetchImpl(webhookUrl, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      'User-Agent': 'AIM-Connect-Cloudflare-Email-Worker/1.0',
      'X-AIM-Email-Timestamp': ts,
      'X-AIM-Message-SHA256': messageSha256,
      'X-AIM-Email-Signature': `sha256=${sigHex}`,
    },
    body: rawJsonBody,
  });

  if (resp.status === 403 && String(env?.REJECT_UNVERIFIED_AT_SMTP || '').toLowerCase() === 'true') {
    message?.setReject?.('550 Sender not authorized for this agent inbox.');
    return { rejected: true, status: resp.status };
  }

  return { forwarded: true, status: resp.status };
}

export default {
  async email(message, env) {
    await processInboundEmailMessage(message, env);
  },
};
