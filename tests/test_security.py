import os
import secrets
import time
import unittest
from unittest.mock import patch

import jwt
from fastapi.testclient import TestClient

from estoque.app import app


class SecurityTests(unittest.TestCase):
    def setUp(self):
        self.secret = secrets.token_hex(32)
        self.enterContext(patch.dict(os.environ, {
            "JWT_SECRET": self.secret, "JWT_AUDIENCE": "", "JWT_ISSUER": "",
        }))
        self.client = self.enterContext(TestClient(app))
        self.list_orders = self.enterContext(patch("estoque.app.listar_ordens", return_value=[]))
        self.claims = {
            "sub": "tester", "exp": int(time.time()) + 60, "tipo": "access", "role": "OPERATOR",
        }

    def token(self, **claims):
        return jwt.encode(self.claims | claims, self.secret, algorithm="HS256")

    def assert_unauthorized(self, response):
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.headers["WWW-Authenticate"], "Bearer")

    def test_fail_closed_without_secret(self):
        with patch.dict(os.environ, {"JWT_SECRET": ""}):
            self.assertEqual(self.client.get("/api/v1/mes/orders").status_code, 503)
            self.assertEqual(self.client.get("/api/v1/mes/events").status_code, 503)
            self.assertEqual(self.client.get("/api/v1/mes/health").status_code, 200)
        self.list_orders.assert_not_called()

    def test_missing_and_malformed_authorization(self):
        for headers in ({}, {"Authorization": "Basic " + self.token()}, {"Authorization": "Bearer garbage"}):
            with self.subTest(headers_present=bool(headers)):
                self.assert_unauthorized(self.client.get("/api/v1/mes/orders", headers=headers))
        self.list_orders.assert_not_called()

    def test_all_gateway_roles_can_access_orders(self):
        for role in ("OPERATOR", "ENGINEER", "MANAGER", "ADMIN"):
            with self.subTest(role=role):
                response = self.client.get("/api/v1/mes/orders", headers={"Authorization": "Bearer " + self.token(role=role)})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json(), {"status": "success", "data": []})

    def test_invalid_signature_and_disallowed_algorithms(self):
        tokens = {
            "wrong key": jwt.encode(self.claims, secrets.token_hex(32), algorithm="HS256"),
            "HS384": jwt.encode(self.claims, self.secret, algorithm="HS384"),
            "none": jwt.encode(self.claims, None, algorithm="none"),
        }
        for name, token in tokens.items():
            with self.subTest(case=name):
                self.assert_unauthorized(self.client.get("/api/v1/mes/orders", headers={"Authorization": "Bearer " + token}))
        self.list_orders.assert_not_called()

    def test_required_claims(self):
        for claim in ("exp", "tipo", "role"):
            with self.subTest(claim=claim):
                claims = dict(self.claims)
                del claims[claim]
                token = jwt.encode(claims, self.secret, algorithm="HS256")
                self.assert_unauthorized(self.client.get("/api/v1/mes/orders", headers={"Authorization": "Bearer " + token}))
        self.list_orders.assert_not_called()

    def test_invalid_claims(self):
        invalid_claims = (
            {"exp": int(time.time()) - 10}, {"exp": []}, {"exp": "invalid"},
            {"exp": str(self.claims["exp"])}, {"tipo": "refresh"},
            {"tipo": "ACCESS"}, {"role": "VIEWER"}, {"role": ["ADMIN"]},
        )
        for claims in invalid_claims:
            with self.subTest(claims=claims):
                headers = {"Authorization": "Bearer " + self.token(**claims)}
                self.assert_unauthorized(self.client.get("/api/v1/mes/orders", headers=headers))
        self.list_orders.assert_not_called()

    def test_type_cannot_replace_or_override_tipo(self):
        claims = self.claims | {"type": "access"}
        del claims["tipo"]
        for payload in (claims, claims | {"tipo": "refresh"}):
            with self.subTest(tipo=payload.get("tipo")):
                token = jwt.encode(payload, self.secret, algorithm="HS256")
                headers = {"Authorization": "Bearer " + token}
                self.assert_unauthorized(self.client.get("/api/v1/mes/orders", headers=headers))
        self.list_orders.assert_not_called()

    def test_configured_audience_and_issuer(self):
        with patch.dict(os.environ, {"JWT_AUDIENCE": "mes", "JWT_ISSUER": "gateway"}):
            for audience, issuer, expected in (("mes", "gateway", 200), ("other", "gateway", 401), ("mes", "other", 401)):
                with self.subTest(audience=audience, issuer=issuer):
                    headers = {"Authorization": "Bearer " + self.token(aud=audience, iss=issuer)}
                    self.assertEqual(self.client.get("/api/v1/mes/orders", headers=headers).status_code, expected)

    def test_sse_rejects_query_tokens_and_refresh_bearer(self):
        # Finite stand-in avoids blocking TestClient if authentication regresses.
        async def stream(_request):
            yield ": connected\n\n"

        with patch("estoque.app.stream_order_events", side_effect=stream) as events:
            query = {"token": self.token(), "access_token": self.token()}
            self.assert_unauthorized(self.client.get("/api/v1/mes/events", params=query))
            headers = {"Authorization": "Bearer " + self.token(tipo="refresh")}
            self.assert_unauthorized(self.client.get("/api/v1/mes/events", headers=headers, params=query))
            events.assert_not_called()
