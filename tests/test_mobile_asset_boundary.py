from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ASSETS = ROOT / "mobile" / "android" / "app" / "src" / "main" / "assets"
FORBIDDEN = (
    b"118-31-74-70",
    b"sslip.io",
    b"10.0.0.1",
)


def test_apk_assets_do_not_embed_hz_addresses():
    offenders = []
    for path in ASSETS.rglob("*"):
        if not path.is_file():
            continue
        raw = path.read_bytes()
        for needle in FORBIDDEN:
            if needle in raw:
                offenders.append((str(path.relative_to(ASSETS)), needle.decode()))
    assert not offenders, offenders
