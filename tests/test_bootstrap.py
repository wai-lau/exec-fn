"""bootstrap.sh stays safe to re-run on the live droplet (2026-12-09 audit, item 19)."""
import re
import subprocess
from pathlib import Path

TEXT = (Path(__file__).resolve().parent.parent / "bootstrap.sh").read_text()
CODE = "\n".join(ln for ln in TEXT.splitlines() if not ln.lstrip().startswith("#"))


def test_parses():
    subprocess.run(["bash", "-n", "-c", TEXT], check=True)


def test_no_system_upgrade():
    assert not re.search(r"apt(-get)?\s+(-\S+\s+)*(dist-|full-)?upgrade", CODE)


def test_live_nginx_site_is_never_rewritten():
    """certbot rewrote the site for HTTPS; the HTTP template is written only when absent."""
    guard = CODE.index('if [ -e "$NGINX_SITE" ]')
    write = CODE.index('cat > "$NGINX_SITE"')
    assert guard < write < CODE.index("NGINXEOF\nfi")
    assert "sites-available/exec-fn <<" not in CODE


def test_reset_refuses_over_uncommitted_work():
    refuse = CODE.index("bootstrap: REFUSED")
    assert CODE.index("status --porcelain") < refuse < CODE.index("reset --hard origin/master")


def test_no_email_address_in_the_public_file():
    found = set(re.findall(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.[A-Za-z]{2,}", CODE))
    assert found <= {"git@github.com"}, found   # the ssh remote form is not an address
    assert "CERTBOT_EMAIL" in CODE
