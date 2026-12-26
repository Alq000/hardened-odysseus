"""odysseus-patches.py against a clean checkout of the reviewed upstream commit (git archive HEAD of the source repo):
it applies, a second run changes nothing (idempotent), and it stops loudly when upstream moved an anchor.
The source repo: $ODY_UPSTREAM (default /work/odysseus here; `cc promote` mounts your ~/.local/share/odysseus/src).
With ODY_REQUIRE_UPSTREAM=1 (tests/run sets it) a missing repo fails instead of skipping.
Run:  python3 -m pytest -q /work/titan-browser/tests/test_odysseus_patches.py"""
import hashlib, os, subprocess, sys
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
PATCHES = os.path.join(os.path.dirname(HERE), "files", "odysseus-patches.py")
UP = os.environ.get("ODY_UPSTREAM", "/work/odysseus")


@pytest.fixture()
def clean(tmp_path):
    if not os.path.isdir(os.path.join(UP, ".git")):
        if os.environ.get("ODY_REQUIRE_UPSTREAM") == "1":
            pytest.fail(f"no upstream git repo at {UP}")
        pytest.skip(f"no upstream git repo at {UP}")
    d = tmp_path / "src"; d.mkdir()
    a = subprocess.run(["git", "-c", "safe.directory=*", "-C", UP, "archive", "HEAD"], capture_output=True, check=True)
    subprocess.run(["tar", "-x", "-C", str(d)], input=a.stdout, check=True)
    return d


def apply(d):
    return subprocess.run([sys.executable, "-I", PATCHES, str(d)], capture_output=True, text=True, timeout=300)


def digest(d):
    h = {}
    for root, dirs, files in os.walk(d):
        dirs[:] = [x for x in dirs if x != "__pycache__"]
        for f in files:
            p = os.path.join(root, f)
            h[os.path.relpath(p, d)] = hashlib.sha256(open(p, "rb").read()).hexdigest()
    return h


def test_patches_apply_to_the_clean_upstream_and_are_idempotent(clean):
    before = digest(clean)
    r = apply(clean)
    assert r.returncode == 0, r.stdout[-3000:] + r.stderr[-3000:]
    assert "all applied" in r.stdout
    after = digest(clean)
    assert after != before                                       # it did something
    r2 = apply(clean)
    assert r2.returncode == 0, r2.stderr[-3000:]
    assert digest(clean) == after, "a second run changed files"
    assert " patched" not in r2.stdout.replace("already patched", ""), r2.stdout[-2000:]


def test_patches_stop_loudly_when_upstream_moved_an_anchor(clean):
    f = clean / "src/agent_runtime/completion.py"
    t = f.read_text()
    assert "if not isinstance(data, dict):" in t
    f.write_text(t.replace("if not isinstance(data, dict):", "if not isinstance(data, dict) :"))   # upstream reformat
    r = apply(clean)
    assert r.returncode != 0
    assert "src/agent_runtime/completion.py" in r.stderr and "upstream changed" in r.stderr, r.stderr[-1500:]


def test_patches_refuse_a_wrong_folder(tmp_path):
    r = apply(tmp_path)
    assert r.returncode != 0
