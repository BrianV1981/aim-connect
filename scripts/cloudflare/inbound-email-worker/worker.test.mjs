import assert from 'node:assert/strict';
import test from 'node:test';

import { processInboundEmailMessage } from './worker.mjs';

function makeRawStream(rawText) {
  const bytes = new TextEncoder().encode(rawText);
  return {
    bytes,
    stream: new ReadableStream({
      start(controller) {
        controller.enqueue(bytes);
        controller.close();
      },
    }),
  };
}

test('Cloudflare Email Worker enforces 5 MB size cap and strips dangerous attachments before signing HMAC webhook', async () => {
  let rejectedReason = '';
  const hugeMsg = {
    from: 'rep@corp.example',
    to: 'joshua+op_1@agents.portal.example',
    rawSize: 6 * 1024 * 1024,
    headers: new Map(),
    setReject(reason) {
      rejectedReason = reason;
    },
  };
  const hugeRes = await processInboundEmailMessage(hugeMsg, {
    AIM_INBOUND_EMAIL_WEBHOOK_SECRET: 'w'.repeat(64),
    AIM_INBOUND_WEBHOOK_URL: 'https://api.portal.example/api/joshua/inbound-email',
  });
  assert.equal(hugeRes.rejected, true);
  assert.equal(rejectedReason.includes('5 MB'), true);

  // Normal RFC 5322 message -> strips .exe/.zip attachments, signs HMAC-SHA256, & POSTs to webhook
  const rawEmail = [
    'Authentication-Results: mx.cloudflare.net; spf=pass smtp.mailfrom=rep@corp.example; dkim=pass header.d=corp.example; dmarc=pass header.from=corp.example',
    'From: Rep <rep@corp.example>',
    'To: joshua+op_1@agents.portal.example',
    'Subject: Territory check',
    'Message-ID: <msg-worker-1@corp.example>',
    '',
    'Show top signage leads in Clearwater.',
  ].join('\r\n');
  const { bytes, stream } = makeRawStream(rawEmail);

  let postedReq = null;
  const fakeFetch = async (url, init) => {
    postedReq = { url, init };
    return new Response(JSON.stringify({ ok: true }), { status: 200 });
  };
  const fakeMimeParser = async () => ({
    subject: 'Territory check',
    messageId: '<msg-worker-1@corp.example>',
    text: 'Show top signage leads in Clearwater.',
    attachments: [
      { filename: 'payload.exe', mimeType: 'application/x-msdownload', content: new Uint8Array([1, 2, 3]) },
      { filename: 'notes.txt', mimeType: 'text/plain', content: new Uint8Array([65, 66]) },
    ],
  });

  const validMsg = {
    from: 'rep@corp.example',
    to: 'joshua+op_1@agents.portal.example',
    raw: stream,
    rawSize: bytes.byteLength,
    headers: new Headers({
      'Authentication-Results':
        'mx.cloudflare.net; spf=pass smtp.mailfrom=rep@corp.example; dkim=pass header.d=corp.example; dmarc=pass header.from=corp.example',
      From: 'Rep <rep@corp.example>',
      To: 'joshua+op_1@agents.portal.example',
      Subject: 'Territory check',
      'Message-ID': '<msg-worker-1@corp.example>',
    }),
    setReject() {
      throw new Error('Unexpected reject');
    },
  };

  const res = await processInboundEmailMessage(
    validMsg,
    {
      AIM_INBOUND_EMAIL_WEBHOOK_SECRET: 'w'.repeat(64),
      AIM_INBOUND_WEBHOOK_URL: 'https://api.portal.example/api/joshua/inbound-email',
    },
    { fetchImpl: fakeFetch, mimeParser: fakeMimeParser }
  );

  assert.equal(res.forwarded, true);
  assert.equal(postedReq.url, 'https://api.portal.example/api/joshua/inbound-email');
  assert.equal(postedReq.init.headers['X-AIM-Email-Signature'].startsWith('sha256='), true);
  assert.equal(Boolean(postedReq.init.headers['X-AIM-Email-Timestamp']), true);
  assert.equal(postedReq.init.headers['X-AIM-Message-SHA256'].length, 64);

  const forwardedBody = JSON.parse(postedReq.init.body);
  assert.equal(forwardedBody.envelope_from, 'rep@corp.example');
  assert.equal(forwardedBody.text_body, 'Show top signage leads in Clearwater.');
  assert.equal(forwardedBody.attachments.length, 2);
  assert.equal(forwardedBody.attachments[0].dropped, true);
  assert.equal(forwardedBody.attachments[0].content, undefined);
});
