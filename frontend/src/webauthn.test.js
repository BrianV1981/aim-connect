import test from 'node:test';
import assert from 'node:assert/strict';
import { extractWebAuthnHttpError } from './webauthn.js';

function mockResp(status, body) {
  return {
    status,
    async json() {
      if (body instanceof Error) throw body;
      return body;
    },
  };
}

test('extractWebAuthnHttpError surfaces exact 401/429 details and reserves not-registered message for 404', async () => {
  assert.equal(
    await extractWebAuthnHttpError(mockResp(404, { detail: 'No credentials found' }), 'fallback'),
    'Device not registered or user not found',
  );
  assert.equal(
    await extractWebAuthnHttpError(mockResp(401, { detail: 'Invalid credentials' }), 'fallback'),
    'Invalid credentials',
  );
  assert.equal(
    await extractWebAuthnHttpError(mockResp(429, { detail: 'Too many attempts. Try again later.' }), 'fallback'),
    'Too many attempts. Try again later.',
  );
  assert.equal(
    await extractWebAuthnHttpError(mockResp(429, new Error('bad json')), 'fallback'),
    'Too many attempts. Try again in 5 minutes.',
  );
});
