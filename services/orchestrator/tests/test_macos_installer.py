import importlib.util
from pathlib import Path
import stat

ROOT = Path(__file__).resolve().parents[3]
INSTALLER_PATH = ROOT / "packaging/macos/installer/install_macos.py"
SPEC = importlib.util.spec_from_file_location("fon_macos_installer", INSTALLER_PATH)
assert SPEC and SPEC.loader
installer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(installer)


def test_installer_replaces_only_auth_token_value(tmp_path: Path) -> None:
    app = tmp_path / "app"
    config = app / "apps/extension/dist/shared/config.js"
    config.parent.mkdir(parents=True)
    config.write_text(
        'export const AUTH_TOKEN = "__FON_AUTH_TOKEN__";\n'
        'if (token === "__FON_AUTH_TOKEN__") throw new Error("not configured");\n',
        encoding="utf-8",
    )

    installer.configure_extension(app, "test-secret")

    content = config.read_text(encoding="utf-8")
    assert 'export const AUTH_TOKEN = "test-secret";' in content
    assert 'token === "__FON_AUTH_TOKEN__"' in content
    assert stat.S_IMODE(config.stat().st_mode) == 0o600


def test_installer_writes_versioned_executable_launcher(tmp_path: Path) -> None:
    applications = tmp_path / "Applications"
    installer.install_launcher(ROOT / "packaging/macos/launcher/Fon.app", applications, "0.1.2")

    target = applications / "Fon.app"
    plist = (target / "Contents/Info.plist").read_text(encoding="utf-8")
    executable = target / "Contents/MacOS/Fon"
    assert "<string>0.1.2</string>" in plist
    assert "@FON_VERSION@" not in plist
    assert executable.stat().st_mode & stat.S_IXUSR
