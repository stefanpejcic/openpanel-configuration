#!/usr/bin/env python3
"""Build Snuffleupagus (https://github.com/jvoisin/snuffleupagus) for every PHP 8.x image the compose template runs.

  update_snuffleupagus.py           build snuffleupagus_lin_X.Y.so where missing, or all of them when upstream has a new release
  update_snuffleupagus.py --force   rebuild all of them
  update_snuffleupagus.py --rules   only regenerate simulation.rules from enforce.rules
  update_snuffleupagus.py --verify  load each .so in its PHP image and check the rules block, log and allow what they should

Unlike ionCube nothing is added to the compose template: Snuffleupagus is off for every user until they turn it on
for a PHP version in OpenPanel, which then adds the mounts to that user's php-fpm-X.Y service.

Each .so is built inside the openpanel/php-fpm:X.Y image itself, so it matches its PHP API, NTS build and glibc.
OpenLiteSpeed (lsphp) is not supported.
"""
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

REPO = "jvoisin/snuffleupagus"
ROOT = Path(__file__).resolve().parents[2]
SP_DIR = ROOT / "php" / "snuffleupagus"
VERSION_FILE = SP_DIR / "VERSION"  # upstream tag the committed .so files were built from
ENFORCE = SP_DIR / "enforce.rules"
SIMULATION = SP_DIR / "simulation.rules"
COMPOSE = ROOT / "docker" / "compose" / "2.0" / "docker-compose.yml"
MIN_PHP = (8, 0)  # upstream CI covers 8.0+, older images are not built
ENGINE = os.environ.get("CONTAINER_ENGINE", "docker")  # podman works too, for a local test

BUILD_SH = r"""
set -e
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq --no-install-recommends gcc make autoconf libc6-dev binutils
cp -r /src /tmp/sp
cd /tmp/sp/src
phpize
./configure --enable-snuffleupagus
make -j"$(nproc)"
strip --strip-unneeded modules/snuffleupagus.so
cp modules/snuffleupagus.so "/out/$SO"
chown "$HOST_UID:$HOST_GID" "/out/$SO"
"""


def vkey(v):
    return tuple(map(int, v.split(".")))


def compose_php_images():
    """{'8.4': 'openpanel/php-fpm:8.4', ...} for the php-fpm-X.Y services in the compose template, PHP 8.0 and up."""
    images, service = {}, None
    for line in COMPOSE.read_text().split("\n"):
        if m := re.match(r"^  (php-fpm-(\d+\.\d+)):\s*$", line):
            service = m.group(2) if vkey(m.group(2)) >= MIN_PHP else None
        elif re.match(r"^  \S", line):
            service = None
        elif service and (m := re.match(r"^    image:\s*(\S+)", line)):
            images[service] = re.sub(r"\$\{[^}]*:-([^}]*)\}", r"\1", m.group(1))  # compose defaults
    return dict(sorted(images.items(), key=lambda kv: vkey(kv[0])))


def latest_release():
    req = urllib.request.Request(f"https://api.github.com/repos/{REPO}/releases/latest",
                                 headers={"Accept": "application/vnd.github+json"})
    if token := os.environ.get("GITHUB_TOKEN"):
        req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req) as r:
        return json.load(r)["tag_name"]


def fetch_source(tag, dest):
    """Extracts the release tarball into dest, returns the source root (the dir with src/ and LICENSE)."""
    url = f"https://github.com/{REPO}/archive/refs/tags/{tag}.tar.gz"
    print(f"[*] Downloading {url}")
    with urllib.request.urlopen(url) as r:
        data = r.read()
    with tarfile.open(fileobj=io.BytesIO(data)) as tar:
        tar.extractall(dest, filter="data")
    return next(p for p in Path(dest).iterdir() if p.is_dir())


def build(version, image, src):
    so = f"snuffleupagus_lin_{version}.so"
    r = subprocess.run(
        [ENGINE, "run", "--rm", "--entrypoint", "sh", "-u", "0",
         "-e", f"SO={so}", "-e", f"HOST_UID={os.getuid()}", "-e", f"HOST_GID={os.getgid()}",
         "-v", f"{src}:/src:ro", "-v", f"{SP_DIR}:/out",
         image, "-c", BUILD_SH],
        capture_output=True, text=True)
    if r.returncode == 0:
        print(f"[✓] PHP {version}: built {so}")
        return True
    tail = "\n".join((r.stdout + r.stderr).strip().splitlines()[-40:])
    print(f"[✗] PHP {version} ({image}): build failed, keeping the existing .so if there is one\n{tail}")
    return False


def make_simulation_rules():
    """simulation.rules = enforce.rules with every rule logging instead of blocking."""
    out = []
    for line in ENFORCE.read_text().split("\n"):
        if line.startswith("sp.disable_function.") and ".drop()" in line:
            line = line.replace(".drop()", ".simulation().drop()", 1)
        elif line.startswith("sp.eval_blacklist.") and line.rstrip().endswith(";"):
            line = line.rstrip()[:-1] + ".simulation();"
        elif line.startswith("sp.") and not line.startswith("sp.log_media"):
            sys.exit(f"[✗] don't know how to make this rule log-only, extend make_simulation_rules(): {line}")
        out.append(line)
    text = "\n".join(out).replace('"Block" mode', '"Log only" mode, GENERATED from enforce.rules, do not edit', 1)
    changed = not SIMULATION.exists() or SIMULATION.read_text() != text
    SIMULATION.write_text(text)
    print("[*] simulation.rules regenerated" if changed else "[*] simulation.rules up to date")


# --verify: mounted the way OpenPanel mounts it for a user (the .so, this folder, <mode>.ini in conf.d, the user's own
# rules folder), each mode loaded through its real .ini via PHP_INI_SCAN_DIR
VERIFY_SH = r"""
mkdir -p /tmp/t/wp-content/uploads /tmp/t/site /etc/snuffleupagus /tmp/ini/enforce /tmp/ini/simulation
echo '<?php system("echo SHELL_RAN");' > /tmp/t/wp-content/uploads/shell.php
echo '<?php system("echo OK_RAN");' > /tmp/t/site/ok.php
echo '<?php eval("system(\"echo EVAL_RAN\");");' > /tmp/t/site/eval.php
echo '<?php putenv("LD_PRELOAD=/tmp/x.so"); echo "PUTENV_RAN\n";' > /tmp/t/site/putenv.php
echo '<?php curl_init("file:///etc/passwd"); echo "CURLFILE_RAN\n";' > /tmp/t/site/curlfile.php
echo '<?php curl_init("https://example.com/"); echo "CURLOK_RAN\n";' > /tmp/t/site/curlok.php
echo '<?php move_uploaded_file("/tmp/none", "/tmp/t/site/x.php"); echo "UPLOAD_RAN\n";' > /tmp/t/site/upload.php
echo '<?php move_uploaded_file("/tmp/none", "/tmp/t/site/my.photo.jpg"); echo "UPLOADOK_RAN\n";' > /tmp/t/site/uploadok.php
cp /etc/openpanel/php/snuffleupagus/enforce.ini /tmp/ini/enforce/zz-snuffleupagus.ini
cp /etc/openpanel/php/snuffleupagus/simulation.ini /tmp/ini/simulation/zz-snuffleupagus.ini
userrules() { printf '%s\n' "$1" > /etc/snuffleupagus/user.rules; }
run() { echo "== $1"; mode=$2; shift 2; PHP_INI_SCAN_DIR=/tmp/ini/$mode php "$@" 2>&1; echo "== exit $?"; }
userrules '# empty'
echo "== modules"; PHP_INI_SCAN_DIR=/tmp/ini/enforce php -m | grep -i '^snuffleupagus$'
for mode in enforce simulation; do
  for f in wp-content/uploads/shell site/ok site/eval site/putenv site/curlfile site/curlok site/upload site/uploadok; do
    run "$mode $f" $mode /tmp/t/$f.php
  done
done
userrules 'sp.disable_function.function("system").filename("/tmp/t/wp-content/uploads/shell.php").allow();'
run "user-allow wp-content/uploads/shell" enforce /tmp/t/wp-content/uploads/shell.php
userrules 'sp.disable_function.function("system").nonsense().drop();'
run "broken user.rules" enforce /tmp/t/wp-content/uploads/shell.php
rm /etc/snuffleupagus/user.rules
run "missing user.rules" enforce /tmp/t/wp-content/uploads/shell.php
"""

# (case, text that must be in its output, text that must not be)
EXPECT = [
    ("enforce wp-content/uploads/shell", "[snuffleupagus]", "SHELL_RAN"),
    ("enforce site/ok", "OK_RAN", "[snuffleupagus]"),
    ("enforce site/eval", "[snuffleupagus]", "EVAL_RAN"),
    ("enforce site/putenv", "[snuffleupagus]", "PUTENV_RAN"),
    ("enforce site/curlfile", "[snuffleupagus]", "CURLFILE_RAN"),
    ("enforce site/curlok", "CURLOK_RAN", "[snuffleupagus]"),
    ("enforce site/upload", "[snuffleupagus]", "UPLOAD_RAN"),
    ("enforce site/uploadok", "UPLOADOK_RAN", "[snuffleupagus]"),
    ("simulation wp-content/uploads/shell", "SHELL_RAN", None),
    ("simulation site/ok", "OK_RAN", "[snuffleupagus]"),
    ("simulation site/eval", "EVAL_RAN", None),
    ("simulation site/putenv", "PUTENV_RAN", None),
    ("simulation site/curlfile", "CURLFILE_RAN", None),
    ("simulation site/upload", "UPLOAD_RAN", None),
    ("user-allow wp-content/uploads/shell", "SHELL_RAN", "[snuffleupagus]"),
    # sp.allow_broken_configuration: PHP keeps running with the protection off, and says so in the log
    ("broken user.rules", "all Snuffleupagus protections are disabled", None),
    ("missing user.rules", "all Snuffleupagus protections are disabled", None),
]
SIM_LOGGED = ["simulation wp-content/uploads/shell", "simulation site/eval", "simulation site/putenv", "simulation site/curlfile", "simulation site/upload"]


def has(out, text):
    """*_RAN markers count only as a whole line of output: since PHP 8.5 a fatal error prints a stack trace with
    the call's arguments, so a blocked system('echo SHELL_RAN') still has SHELL_RAN in it."""
    if text.endswith("_RAN"):
        return any(line.strip() == text for line in out.split("\n"))
    return text in out


def split_cases(out):
    cases, name = {}, None
    for line in out.split("\n"):
        if line.startswith("== ") and not line.startswith("== exit"):
            name = line[3:].strip()
            cases[name] = ""
        elif name:
            cases[name] += line + "\n"
    return cases


def verify():
    failures = 0
    for version, image in compose_php_images().items():
        so = SP_DIR / f"snuffleupagus_lin_{version}.so"
        if not so.exists():
            print(f"[-] PHP {version}: no {so.name}, skipped")
            continue
        r = subprocess.run([ENGINE, "run", "--rm", "--entrypoint", "sh",
                            "-v", f"{so}:/usr/local/lib/php/extensions/snuffleupagus.so:ro",
                            "-v", f"{SP_DIR}:/etc/openpanel/php/snuffleupagus:ro",
                            image, "-c", VERIFY_SH], capture_output=True, text=True)
        cases = split_cases(r.stdout + r.stderr)
        bad = []
        if "snuffleupagus" not in cases.get("modules", "").lower():
            bad.append("not loaded:\n" + cases.get("modules", r.stdout + r.stderr))
        else:
            for case, want, unwanted in EXPECT:
                out = cases.get(case, "")
                if not has(out, want) or (unwanted and has(out, unwanted)):
                    bad.append(f"{case}: expected {want!r}" + (f" and no {unwanted!r}" if unwanted else "") + f", got:\n{out}")
            for case in SIM_LOGGED:
                if "[snuffleupagus]" not in cases.get(case, ""):
                    bad.append(f"{case}: not logged:\n{cases.get(case, '')}")
        if bad:
            failures += 1
            print(f"[✗] PHP {version} ({image}):\n  " + "\n  ".join(bad))
        else:
            print(f"[✓] PHP {version}: blocks, logs and allows as expected")
    return failures


def main():
    if "--rules" in sys.argv:
        make_simulation_rules()
        return
    if "--verify" in sys.argv:
        sys.exit(1 if verify() else 0)

    make_simulation_rules()
    images = compose_php_images()
    built = VERSION_FILE.read_text().strip() if VERSION_FILE.exists() else ""
    tag = latest_release()
    rebuild_all = "--force" in sys.argv or tag != built
    todo = {v: img for v, img in images.items()
            if rebuild_all or not (SP_DIR / f"snuffleupagus_lin_{v}.so").exists()}
    print(f"[*] Snuffleupagus {tag} (built: {built or 'none'}), PHP {', '.join(images)}")
    if not todo:
        print("[*] All .so files are up to date")
        return

    had = {v for v in todo if (SP_DIR / f"snuffleupagus_lin_{v}.so").exists()}
    with tempfile.TemporaryDirectory() as tmp:
        src = fetch_source(tag, tmp)
        ok = [v for v, img in todo.items() if build(v, img, src)]
        shutil.copy2(src / "LICENSE", SP_DIR / "LICENSE")
    if rebuild_all and had <= set(ok):
        # every .so we ship is now from this tag; a version that never built (e.g. a PHP upstream doesn't support yet)
        # doesn't hold this back, it is retried on every run since its .so is missing
        VERSION_FILE.write_text(tag + "\n")
    if len(ok) < len(todo):
        print(f"[!] Not built: {', '.join(sorted(set(todo) - set(ok), key=vkey))}")


if __name__ == "__main__":
    main()
