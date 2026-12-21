"""실제 라우트의 결정적 내보내기 및 드리프트 검출."""

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_openapi_snapshot(tmp_path: Path) -> None:
    command = [sys.executable, str(ROOT / "scripts/export_openapi.py"), "--check"]
    snapshot = ROOT / "openapi.json"
    schema = json.loads(snapshot.read_text(encoding="utf-8"))
    assert schema["paths"] and not schema.get("servers")
    models = schema["components"]["schemas"]
    assert set(models["ValidationError"]["properties"]) == {"loc", "msg", "type"}
    assert set(models["HTTPValidationError"]["properties"]) == {"detail"}
    subprocess.run(command, cwd=tmp_path, check=True)
    changed = tmp_path / "changed.json"
    changed.write_text("{}", encoding="utf-8")
    result = subprocess.run([*command, "--output", str(changed)], cwd=tmp_path, check=False)
    assert result.returncode == 1
    assert changed.read_text(encoding="utf-8") == "{}"


def test_ops_require_proxy_and_actor() -> None:
    schema = json.loads((ROOT / "openapi.json").read_text(encoding="utf-8"))
    schemes = schema["components"]["securitySchemes"]
    for name, header in (("AdminProxy", "X-KTC-Admin-Proxy-Secret"), ("AdminActor", "X-KTC-Actor")):
        assert schemes[name]["type"] == "apiKey"
        assert schemes[name]["in"] == "header"
        assert schemes[name]["name"] == header
    paths = schema["paths"]
    ops = {path: item for path, item in paths.items() if path.startswith("/api/v1/admin/ops/")}
    assert "post" in ops["/api/v1/admin/ops/actions"]
    assert "get" in ops["/api/v1/admin/ops/capabilities"]
    for item in ops.values():
        for method, operation in item.items():
            if method not in {"parameters", "summary", "description", "servers", "$ref"}:
                assert operation["security"] == [{"AdminProxy": [], "AdminActor": []}]
    assert not paths["/health"]["get"].get("security")
