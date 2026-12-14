"""관리자 프록시의 실제 피어와 인증 헤더를 함께 검사한다."""

from fastapi import Request
from ktc.core.config import Settings
from ktc.core.security import resolve_admin_proxy_actor


def test_admin_proxy_skips_invalid_cidr_and_checks_direct_peer(caplog):
    settings = Settings(
        KTC_ADMIN_TRUSTED_PROXY_CIDRS="bad-cidr,192.0.2.17/24",
        KTC_ADMIN_PROXY_SECRET="proxy-secret-with-enough-length",
    )

    def resolve(peer: str, secret: bytes) -> str | None:
        request = Request(
            {
                "type": "http",
                "client": (peer, 443),
                "headers": [
                    (b"x-ktc-actor", b" alice "),
                    (b"x-ktc-admin-proxy-secret", secret),
                    (b"x-forwarded-for", b"192.0.2.1"),
                ],
            }
        )
        return resolve_admin_proxy_actor(request, settings)

    secret = b"proxy-secret-with-enough-length"
    assert resolve("192.0.2.1", secret) == "alice"
    assert "bad-cidr" in caplog.text
    assert resolve("198.51.100.1", secret) is None
    assert resolve("192.0.2.1", b"\xff") is None
