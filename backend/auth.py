"""Strict verification of Supabase Auth access tokens.

The verifier is pinned to one configured algorithm and issuer. HS256 uses a
server-only legacy secret; ES256/RS256 use public keys discovered from the
issuer-derived Supabase JWKS endpoint. It never falls back across algorithms.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import math
import os
import threading
import time
from typing import Any, Callable
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from urllib.parse import urlsplit
from uuid import UUID

from .persistence import AuthenticatedPrincipal


class AuthenticationError(ValueError):
    pass


class AuthenticationConfigurationError(RuntimeError):
    def __init__(self, message: str, *, category=None, upstream_status=None):
        super().__init__(message)
        self.category = category
        self.upstream_status = upstream_status


class _JwksHttpError(AuthenticationError):
    def __init__(self, status_code: int):
        super().__init__('JWKS HTTP request failed')
        self.status_code = status_code


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise AuthenticationError('JWT contains duplicate JSON keys')
        result[key] = value
    return result


def _decode_part(part: str) -> bytes:
    if not part or any(char not in 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_' for char in part):
        raise AuthenticationError('Malformed bearer token')
    try:
        return base64.urlsafe_b64decode(part + '=' * (-len(part) % 4))
    except (ValueError, binascii.Error):
        raise AuthenticationError('Malformed bearer token') from None


def _numeric_claim(claims: dict[str, Any], key: str, *, required: bool):
    value = claims.get(key)
    if value is None and not required:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise AuthenticationError('Invalid token lifetime')
    try:
        normalized = float(value)
    except (OverflowError, ValueError):
        raise AuthenticationError('Invalid token lifetime') from None
    if not math.isfinite(normalized):
        raise AuthenticationError('Invalid token lifetime')
    return normalized


def _decode_json(raw: bytes):
    try:
        value = json.loads(raw.decode('utf-8'), object_pairs_hook=_unique_object)
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise AuthenticationError('Malformed bearer token') from None
    if not isinstance(value, dict):
        raise AuthenticationError('Malformed bearer token')
    return value


def _b64url_int(value: str) -> int:
    try:
        return int.from_bytes(_decode_part(value), 'big')
    except (TypeError, ValueError):
        raise AuthenticationError('Invalid public signing key') from None


class _JwksCache:
    def __init__(self, url: str, *, fetcher: Callable[[str], dict] | None = None,
                 clock=time.time, ttl_seconds: int = 300):
        self.url = url
        self.fetcher = fetcher or self._fetch
        self.clock = clock
        self.ttl_seconds = ttl_seconds
        self._lock = threading.Lock()
        self._keys: list[dict] | None = None
        self._expires_at = 0.0

    @staticmethod
    def _fetch(url: str):
        request = Request(url, headers={'Accept': 'application/json', 'User-Agent': 'CampaignCrew-AuthVerifier/1'})
        try:
            with urlopen(request, timeout=4) as response:
                if response.geturl() != url or response.status != 200:
                    raise AuthenticationError('Supabase signing-key endpoint returned an unexpected response')
                raw = response.read(65_537)
        except HTTPError as exc:
            exc.read(1024)
            raise _JwksHttpError(exc.code) from None
        except AuthenticationError:
            raise
        except Exception:
            raise AuthenticationError('Supabase signing keys are unavailable') from None
        if len(raw) > 65_536:
            raise AuthenticationError('Supabase signing-key response is too large')
        value = _decode_json(raw)
        keys = value.get('keys')
        if not isinstance(keys, list) or not 1 <= len(keys) <= 32 or any(not isinstance(key, dict) for key in keys):
            raise AuthenticationError('Supabase signing-key set is invalid')
        return keys

    def get(self, *, refresh: bool = False):
        with self._lock:
            if not refresh and self._keys is not None and self.clock() < self._expires_at:
                return self._keys
            try:
                keys = self.fetcher(self.url)
            except _JwksHttpError as exc:
                raise AuthenticationConfigurationError(
                    'Supabase signing-key endpoint response is invalid',
                    category='jwks_http_error', upstream_status=exc.status_code) from None
            except AuthenticationError as exc:
                if str(exc) == 'Supabase signing keys are unavailable':
                    raise AuthenticationConfigurationError('Supabase signing keys are unavailable',
                                                            category='jwks_unavailable') from None
                raise AuthenticationConfigurationError('Supabase signing-key endpoint response is invalid',
                                                        category='jwks_response_invalid') from None
            except Exception:
                raise AuthenticationConfigurationError('Supabase signing keys are unavailable',
                                                        category='jwks_unavailable') from None
            if not isinstance(keys, list) or not 1 <= len(keys) <= 32 or any(not isinstance(key, dict) for key in keys):
                raise AuthenticationConfigurationError('Supabase signing-key set is invalid')
            self._keys = keys
            self._expires_at = self.clock() + self.ttl_seconds
            return keys


class SupabaseTokenVerifier:
    SUPPORTED = ('HS256', 'ES256', 'RS256')

    def __init__(self, algorithm: str, issuer: str, *, secret: str | None = None,
                 jwks_fetcher: Callable[[str], dict] | None = None,
                 clock=time.time, leeway_seconds: int = 30):
        if algorithm not in self.SUPPORTED:
            raise AuthenticationConfigurationError('Unsupported configured Supabase signing algorithm')
        parsed_issuer = urlsplit(issuer) if isinstance(issuer, str) else None
        if (parsed_issuer is None or parsed_issuer.scheme != 'https' or not parsed_issuer.hostname
                or parsed_issuer.username or parsed_issuer.password or parsed_issuer.path != '/auth/v1'
                or parsed_issuer.query or parsed_issuer.fragment):
            raise AuthenticationConfigurationError('Expected exact HTTPS Supabase Auth issuer')
        if not 0 <= leeway_seconds <= 120:
            raise AuthenticationConfigurationError('Invalid JWT clock leeway')
        self.algorithm = algorithm
        self.issuer = issuer
        self.clock = clock
        self.leeway_seconds = leeway_seconds
        self._secret = None
        self._jwks = None
        if algorithm == 'HS256':
            if not isinstance(secret, str) or len(secret.encode('utf-8')) < 32:
                raise AuthenticationConfigurationError('Supabase HS256 signing secret is missing or too short')
            self._secret = secret.encode('utf-8')
            if jwks_fetcher is not None:
                raise AuthenticationConfigurationError('HS256 verifier cannot accept a JWKS source')
        else:
            if secret is not None:
                raise AuthenticationConfigurationError('Do not configure a shared secret for asymmetric verification')
            try:
                import cryptography  # noqa: F401
            except ImportError:
                raise AuthenticationConfigurationError('Install the pinned cryptography dependency for JWKS verification') from None
            origin = f'{parsed_issuer.scheme}://{parsed_issuer.netloc}'
            self._jwks = _JwksCache(origin + '/auth/v1/.well-known/jwks.json', fetcher=jwks_fetcher, clock=clock)

    @classmethod
    def from_environment(cls, *, clock=time.time):
        issuer = os.environ.get('CAMPAIGN_AUTH_ISSUER', '')
        algorithm = os.environ.get('CAMPAIGN_AUTH_ALGORITHM', '').upper()
        secret = os.environ.get('CAMPAIGN_AUTH_HS256_SECRET', '')
        static_jwks = os.environ.get('CAMPAIGN_AUTH_JWKS_JSON', '')
        if not issuer:
            raise AuthenticationConfigurationError('Supabase Auth verification is not configured')
        if not algorithm:
            raise AuthenticationConfigurationError('Set CAMPAIGN_AUTH_ALGORITHM to the project signing algorithm')
        if algorithm == 'HS256':
            if not secret or static_jwks:
                raise AuthenticationConfigurationError('Server-only HS256 signing secret is required')
            return cls(algorithm, issuer, secret=secret, clock=clock)
        if secret:
            raise AuthenticationConfigurationError('Remove CAMPAIGN_AUTH_HS256_SECRET for asymmetric signing')
        jwks_fetcher = None
        if static_jwks:
            if len(static_jwks.encode('utf-8')) > 65_536:
                raise AuthenticationConfigurationError('Configured JWKS exceeds the size limit')
            try:
                jwks_document = _decode_json(static_jwks.encode('utf-8'))
            except AuthenticationError:
                raise AuthenticationConfigurationError('Configured JWKS JSON is invalid') from None
            public_keys = jwks_document.get('keys')
            private_fields = {'d', 'p', 'q', 'dp', 'dq', 'qi', 'oth'}
            if (not isinstance(public_keys, list) or not 1 <= len(public_keys) <= 32
                    or any(not isinstance(key, dict) or private_fields.intersection(key) for key in public_keys)):
                raise AuthenticationConfigurationError('Configured JWKS must contain public keys only')
            jwks_fetcher = lambda _url: public_keys
        return cls(algorithm, issuer, jwks_fetcher=jwks_fetcher, clock=clock)

    def verify(self, token: str) -> AuthenticatedPrincipal:
        if not isinstance(token, str) or len(token) > 16_384:
            raise AuthenticationError('Malformed bearer token')
        parts = token.split('.')
        if len(parts) != 3:
            raise AuthenticationError('Malformed bearer token')
        header_raw, claims_raw, signature_raw = parts
        header = _decode_json(_decode_part(header_raw))
        claims = _decode_json(_decode_part(claims_raw))
        if (header.get('alg') != self.algorithm or header.get('typ', 'JWT') != 'JWT'
                or header.get('b64', True) is not True or 'crit' in header
                or 'jku' in header or 'x5u' in header):
            raise AuthenticationError('Unsupported token signing algorithm or header')
        signed = f'{header_raw}.{claims_raw}'.encode('ascii')
        signature = _decode_part(signature_raw)
        if self.algorithm == 'HS256':
            valid = hmac.compare_digest(hmac.new(self._secret, signed, hashlib.sha256).digest(), signature)
        else:
            valid = self._verify_jwks_signature(header, signed, signature)
        if not valid:
            raise AuthenticationError('Invalid bearer token signature')

        now = self.clock()
        expiry = _numeric_claim(claims, 'exp', required=True)
        not_before = _numeric_claim(claims, 'nbf', required=False)
        issued_at = _numeric_claim(claims, 'iat', required=False)
        if not_before is not None and expiry <= not_before:
            raise AuthenticationError('Invalid token lifetime')
        if issued_at is not None and expiry <= issued_at:
            raise AuthenticationError('Invalid token lifetime')
        if expiry <= now - self.leeway_seconds:
            raise AuthenticationError('Bearer token expired')
        if not_before is not None and not_before > now + self.leeway_seconds:
            raise AuthenticationError('Bearer token is not active')
        if issued_at is not None and issued_at > now + self.leeway_seconds:
            raise AuthenticationError('Bearer token issued in the future')
        if claims.get('iss') != self.issuer:
            raise AuthenticationError('Bearer token issuer mismatch')
        audience = claims.get('aud')
        if not (audience == 'authenticated' or (isinstance(audience, list) and 'authenticated' in audience)):
            raise AuthenticationError('Bearer token audience mismatch')
        if claims.get('role') != 'authenticated':
            raise AuthenticationError('Bearer token role is not authenticated')
        if claims.get('is_anonymous') is True:
            raise AuthenticationError('Anonymous Auth sessions are not allowed')
        subject = claims.get('sub')
        if not isinstance(subject, str) or not subject.strip():
            raise AuthenticationError('Bearer token subject missing')
        try:
            subject = str(UUID(subject))
        except (ValueError, TypeError, AttributeError):
            raise AuthenticationError('Bearer token subject is not a Supabase user UUID') from None
        return AuthenticatedPrincipal(subject=subject, issuer=self.issuer)

    def _verify_jwks_signature(self, header: dict, signed: bytes, signature: bytes) -> bool:
        kid = header.get('kid')
        if not isinstance(kid, str) or not kid or len(kid) > 256:
            raise AuthenticationError('Asymmetric token is missing a valid key id')
        candidates = [key for key in self._jwks.get() if key.get('kid') == kid]
        if not candidates:
            candidates = [key for key in self._jwks.get(refresh=True) if key.get('kid') == kid]
        if len(candidates) != 1:
            raise AuthenticationError('No unique trusted signing key matches this token')
        key = candidates[0]
        key_ops = key.get('key_ops')
        if (key.get('use', 'sig') != 'sig'
                or (key_ops is not None and (not isinstance(key_ops, list) or 'verify' not in key_ops))):
            raise AuthenticationError('Signing key is not authorized for verification')
        if key.get('alg', self.algorithm) != self.algorithm:
            raise AuthenticationError('Signing key algorithm mismatch')
        try:
            from cryptography.exceptions import InvalidSignature
            from cryptography.hazmat.primitives import hashes
            from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa

            if self.algorithm == 'RS256' and key.get('kty') == 'RSA':
                modulus, exponent = _b64url_int(key.get('n')), _b64url_int(key.get('e'))
                if modulus.bit_length() < 2048:
                    raise AuthenticationError('RSA signing key is below the 2048-bit minimum')
                public_key = rsa.RSAPublicNumbers(exponent, modulus).public_key()
                public_key.verify(signature, signed, padding.PKCS1v15(), hashes.SHA256())
            elif self.algorithm == 'ES256' and key.get('kty') == 'EC' and key.get('crv') == 'P-256':
                x, y = _b64url_int(key.get('x')), _b64url_int(key.get('y'))
                public_key = ec.EllipticCurvePublicNumbers(x, y, ec.SECP256R1()).public_key()
                if len(signature) != 64:
                    return False
                from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
                der_signature = encode_dss_signature(int.from_bytes(signature[:32], 'big'),
                                                     int.from_bytes(signature[32:], 'big'))
                public_key.verify(der_signature, signed, ec.ECDSA(hashes.SHA256()))
            else:
                raise AuthenticationError('Public signing key type does not match configured algorithm')
            return True
        except ImportError:
            raise AuthenticationConfigurationError('Install the pinned cryptography dependency for JWKS verification') from None
        except InvalidSignature:
            return False
        except AuthenticationError:
            raise
        except Exception:
            raise AuthenticationError('Invalid public signing key') from None
