"""Webhook authentication for Vapi (shared secret) and Twilio (request signature)."""
import base64
import hashlib
import hmac


def vapi_secret_ok(expected: str | None, header_value: str | None) -> bool:
    if not expected:  # not configured: allow (local development)
        return True
    return bool(header_value) and hmac.compare_digest(expected, header_value)


def twilio_signature(auth_token: str, url: str, params: dict) -> str:
    """Twilio's scheme: HMAC-SHA1 over the full URL plus each POST param name+value, sorted by name."""
    payload = url + "".join(k + params[k] for k in sorted(params))
    digest = hmac.new(auth_token.encode(), payload.encode(), hashlib.sha1).digest()
    return base64.b64encode(digest).decode()


def twilio_signature_ok(auth_token: str | None, url: str, params: dict, header_value: str | None) -> bool:
    if not auth_token:
        return True
    return bool(header_value) and hmac.compare_digest(twilio_signature(auth_token, url, params), header_value)
