import base64
import hashlib
import hmac
import json
import time
import unittest
from unittest.mock import patch

try:
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
    from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
    CRYPTO_AVAILABLE = True
except ImportError:
    CRYPTO_AVAILABLE = False

from backend.auth import (AuthenticationConfigurationError, AuthenticationError,
                          SupabaseTokenVerifier, _JwksHttpError)


SECRET = 'test-only-supabase-hs256-secret-0123456789'
ISSUER = 'https://campaigncrew-test.supabase.co/auth/v1'
SUBJECT = '11111111-1111-4111-8111-111111111111'


def _b64(value):
    return base64.urlsafe_b64encode(value).rstrip(b'=').decode('ascii')


def _int_b64(value):
    return _b64(value.to_bytes((value.bit_length() + 7) // 8, 'big'))


def _token(header, claims, signer):
    first = _b64(json.dumps(header, separators=(',', ':')).encode())
    second = _b64(json.dumps(claims, separators=(',', ':')).encode())
    signed = f'{first}.{second}'.encode('ascii')
    return f'{first}.{second}.{_b64(signer(signed))}'


def _claims(**overrides):
    now = int(time.time())
    return {'iss': ISSUER, 'aud': 'authenticated', 'role': 'authenticated',
            'sub': SUBJECT, 'iat': now, 'exp': now + 600, **overrides}


def hs_token(*, claims=None, header=None, secret=SECRET):
    signing_key = {'alg': 'HS256', 'typ': 'JWT', **(header or {})}
    return _token(signing_key, _claims(**(claims or {})),
                  lambda signed: hmac.new(secret.encode(), signed, hashlib.sha256).digest())


class SupabaseTokenVerificationTests(unittest.TestCase):
    def test_hs256_valid_access_token_and_claim_rejections(self):
        verifier = SupabaseTokenVerifier('HS256', ISSUER, secret=SECRET)
        self.assertEqual(verifier.verify(hs_token()).subject, SUBJECT)
        tokens = [
            hs_token(secret='different-secret-01234567890123456789'),
            hs_token(header={'alg': 'none'}),
            hs_token(claims={'iss': 'https://attacker.example/auth/v1'}),
            hs_token(claims={'aud': 'anon'}),
            hs_token(claims={'role': 'service_role'}),
            hs_token(claims={'is_anonymous': True}),
            hs_token(claims={'exp': int(time.time()) - 1000}),
            hs_token(claims={'sub': 'not-a-uuid'}),
            hs_token(claims={'iat': int(time.time()) + 1000}),
            hs_token(claims={'exp': 1, 'nbf': 2}),
            hs_token(claims={'exp': 10 ** 1000}),
        ]
        for token in tokens:
            with self.subTest(token=token[:16]), self.assertRaises(AuthenticationError):
                verifier.verify(token)

    def test_duplicate_claims_and_malformed_tokens_rejected(self):
        header = _b64(b'{"alg":"HS256","typ":"JWT"}')
        payload = _b64(b'{"iss":"x","iss":"y"}')
        signature = _b64(hmac.new(SECRET.encode(), f'{header}.{payload}'.encode(), hashlib.sha256).digest())
        verifier = SupabaseTokenVerifier('HS256', ISSUER, secret=SECRET)
        for token in (f'{header}.{payload}.{signature}', 'not-a-jwt', ''):
            with self.subTest(token=token[:12]), self.assertRaises(AuthenticationError):
                verifier.verify(token)

    @unittest.skipUnless(CRYPTO_AVAILABLE, 'cryptography dependency not installed in this local runtime')
    def test_es256_verifies_jwks_key_rotation_and_project_scoping(self):
        private = ec.generate_private_key(ec.SECP256R1())
        public = private.public_key().public_numbers()
        jwk = {'kty': 'EC', 'crv': 'P-256', 'kid': 'campaigncrew-es-key', 'use': 'sig', 'alg': 'ES256',
               'x': _int_b64(public.x), 'y': _int_b64(public.y)}
        calls = []

        def fetcher(url):
            calls.append(url)
            return [jwk]

        verifier = SupabaseTokenVerifier('ES256', ISSUER, jwks_fetcher=fetcher)

        def sign(signed):
            der = private.sign(signed, ec.ECDSA(hashes.SHA256()))
            r, s = decode_dss_signature(der)
            return r.to_bytes(32, 'big') + s.to_bytes(32, 'big')

        def token(claims=None, kid='campaigncrew-es-key'):
            return _token({'alg': 'ES256', 'typ': 'JWT', 'kid': kid}, _claims(**(claims or {})), sign)

        self.assertEqual(verifier.verify(token()).subject, SUBJECT)
        self.assertEqual(calls, ['https://campaigncrew-test.supabase.co/auth/v1/.well-known/jwks.json'])
        self.assertEqual(verifier.verify(token()).subject, SUBJECT)
        with self.assertRaises(AuthenticationError):
            verifier.verify(token({'iss': 'https://wrong-project.supabase.co/auth/v1'}))
        with self.assertRaises(AuthenticationError):
            verifier.verify(token(kid='unknown-kid'))

    @unittest.skipUnless(CRYPTO_AVAILABLE, 'cryptography dependency not installed in this local runtime')
    def test_rs256_verifies_jwks_key(self):
        private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        public = private.public_key().public_numbers()
        jwk = {'kty': 'RSA', 'kid': 'campaigncrew-rsa-key', 'use': 'sig', 'alg': 'RS256',
               'n': _int_b64(public.n), 'e': _int_b64(public.e)}
        verifier = SupabaseTokenVerifier('RS256', ISSUER, jwks_fetcher=lambda _url: [jwk])
        token = _token({'alg': 'RS256', 'typ': 'JWT', 'kid': jwk['kid']}, _claims(),
                       lambda signed: private.sign(signed, padding.PKCS1v15(), hashes.SHA256()))
        self.assertEqual(verifier.verify(token).subject, SUBJECT)

    @unittest.skipUnless(CRYPTO_AVAILABLE, 'cryptography dependency not installed in this local runtime')
    def test_static_project_jwks_configuration_verifies_without_network(self):
        private = ec.generate_private_key(ec.SECP256R1())
        public = private.public_key().public_numbers()
        jwk = {'kty': 'EC', 'crv': 'P-256', 'kid': 'static-project-key', 'use': 'sig', 'alg': 'ES256',
               'x': _int_b64(public.x), 'y': _int_b64(public.y)}
        token = _token({'alg': 'ES256', 'typ': 'JWT', 'kid': jwk['kid']}, _claims(),
                       lambda signed: (lambda rs: rs[0].to_bytes(32, 'big') + rs[1].to_bytes(32, 'big'))(
                           decode_dss_signature(private.sign(signed, ec.ECDSA(hashes.SHA256())))))
        env = {'CAMPAIGN_AUTH_ISSUER': ISSUER, 'CAMPAIGN_AUTH_ALGORITHM': 'ES256',
               'CAMPAIGN_AUTH_JWKS_JSON': json.dumps({'keys': [jwk]})}
        with patch.dict('os.environ', env, clear=False):
            verifier = SupabaseTokenVerifier.from_environment()
        self.assertEqual(verifier.verify(token).subject, SUBJECT)

    @unittest.skipUnless(CRYPTO_AVAILABLE, 'cryptography dependency not installed in this local runtime')
    def test_static_jwks_rejects_private_key_material(self):
        env = {'CAMPAIGN_AUTH_ISSUER': ISSUER, 'CAMPAIGN_AUTH_ALGORITHM': 'ES256',
               'CAMPAIGN_AUTH_JWKS_JSON': json.dumps({'keys': [{'kty': 'EC', 'd': 'must-not-be-present'}]})}
        with patch.dict('os.environ', env, clear=False):
            with self.assertRaises(AuthenticationConfigurationError):
                SupabaseTokenVerifier.from_environment()

    @unittest.skipUnless(CRYPTO_AVAILABLE, 'cryptography dependency not installed in this local runtime')
    def test_jwks_fetch_unavailable_is_distinguished_from_invalid_response(self):
        def unavailable(_url):
            raise AuthenticationError('Supabase signing keys are unavailable')

        verifier = SupabaseTokenVerifier('ES256', ISSUER, jwks_fetcher=unavailable)
        with self.assertRaises(AuthenticationConfigurationError) as unavailable_error:
            verifier._jwks.get()
        self.assertEqual(str(unavailable_error.exception), 'Supabase signing keys are unavailable')

        def invalid(_url):
            raise AuthenticationError('Malformed bearer token')

        verifier = SupabaseTokenVerifier('ES256', ISSUER, jwks_fetcher=invalid)
        with self.assertRaises(AuthenticationConfigurationError) as invalid_error:
            verifier._jwks.get()
        self.assertEqual(str(invalid_error.exception),
                         'Supabase signing-key endpoint response is invalid')

        def upstream_error(_url):
            raise _JwksHttpError(503)

        verifier = SupabaseTokenVerifier('ES256', ISSUER, jwks_fetcher=upstream_error)
        with self.assertRaises(AuthenticationConfigurationError) as http_error:
            verifier._jwks.get()
        self.assertEqual(http_error.exception.category, 'jwks_http_error')
        self.assertEqual(http_error.exception.upstream_status, 503)

    @unittest.skipUnless(CRYPTO_AVAILABLE, 'cryptography dependency not installed in this local runtime')
    def test_asymmetric_verifier_fails_closed_on_wrong_key_alg_and_bad_signature(self):
        private = ec.generate_private_key(ec.SECP256R1())
        public = private.public_key().public_numbers()
        jwk = {'kty': 'EC', 'crv': 'P-256', 'kid': 'trusted', 'use': 'sig', 'alg': 'ES256',
               'x': _int_b64(public.x), 'y': _int_b64(public.y)}
        verifier = SupabaseTokenVerifier('ES256', ISSUER, jwks_fetcher=lambda _url: [jwk])
        token = _token({'alg': 'ES256', 'typ': 'JWT', 'kid': 'trusted'}, _claims(),
                       lambda signed: private.sign(signed, ec.ECDSA(hashes.SHA256())))
        with self.assertRaises(AuthenticationError):
            verifier.verify(token)
        with self.assertRaises(AuthenticationConfigurationError):
            SupabaseTokenVerifier('EdDSA', ISSUER)
        with self.assertRaises(AuthenticationConfigurationError):
            SupabaseTokenVerifier('ES256', ISSUER, secret=SECRET)


if __name__ == '__main__':
    unittest.main()
