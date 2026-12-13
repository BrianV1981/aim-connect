import { startRegistration, startAuthentication } from '@simplewebauthn/browser';

export async function registerWebAuthn(apiToken) {
  try {
    const resp = await fetch('/api/webauthn/register/options', {
      headers: { 'x-api-token': apiToken }
    });
    const { options } = await resp.json();
    
    if (!options) throw new Error("Could not get registration options");
    
    const attResp = await startRegistration({ optionsJSON: options });
    
    const verifyResp = await fetch('/api/webauthn/register/verify', {
      method: 'POST',
      headers: { 
        'Content-Type': 'application/json',
        'x-api-token': apiToken
      },
      body: JSON.stringify({ response: attResp })
    });
    
    const verifyResult = await verifyResp.json();
    if (verifyResult.status === 'success') {
      return { success: true };
    }
    return { success: false, error: 'Server rejected verification' };
  } catch (error) {
    console.error("WebAuthn Registration Error:", error);
    return { success: false, error: error.message || error.toString() };
  }
}

export async function extractWebAuthnHttpError(resp, fallbackMessage) {
  try {
    const errBody = await resp.json();
    if (errBody && typeof errBody.detail === 'string' && errBody.detail.trim()) {
      if (resp.status === 404) {
        return 'Device not registered or user not found';
      }
      return errBody.detail.trim();
    }
  } catch {
    // Ignore non-JSON body
  }
  if (resp.status === 404) {
    return 'Device not registered or user not found';
  }
  if (resp.status === 429) {
    return 'Too many attempts. Try again in 5 minutes.';
  }
  if (resp.status === 401 || resp.status === 403) {
    return 'Passkey authentication rejected by server';
  }
  return fallbackMessage;
}

export async function authenticateWebAuthn(username) {
  const effectiveUser = (username || '').trim() || 'admin';
  try {
    const resp = await fetch('/api/webauthn/authenticate/options', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username: effectiveUser, passphrase: effectiveUser })
    });
    
    if (!resp.ok) {
      throw new Error(await extractWebAuthnHttpError(resp, 'Device not registered or user not found'));
    }
    
    const { options } = await resp.json();
    
    const asseResp = await startAuthentication({ optionsJSON: options });
    
    const verifyResp = await fetch('/api/webauthn/authenticate/verify', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ username: effectiveUser, passphrase: effectiveUser, response: asseResp })
    });
    
    if (!verifyResp.ok) {
      throw new Error(await extractWebAuthnHttpError(verifyResp, 'Authentication failed on server'));
    }
    
    const verifyResult = await verifyResp.json();
    const headerBuildId = verifyResp.headers?.get?.('x-aim-build') || '';
    return {
      success: true,
      token: verifyResult.token,
      buildId: verifyResult.build_id || headerBuildId,
    };
  } catch (error) {
    console.error("WebAuthn Auth Error:", error);
    return { success: false, error: error.message || error.toString() };
  }
}
