"""Publishing and the proof of origin, as far as files can show it (0007, part 3).
ci/update_test.py tests what happens with them."""

import re
from pathlib import Path

from fitness_tracker import update

PROJECT = Path(__file__).parent.parent
PIPELINE = (PROJECT / ".github/workflows/pipeline.yml").read_text()
# The checks that the lock on main requires (README).
CHECKS = [
    "code",
    "backend-tests",
    "build",
    "container",
    "browser",
    "secret-scan",
    "dependency-scan",
    "image-scan",
]


def jobs() -> dict[str, str]:
    text = PIPELINE.partition("\njobs:\n")[2]
    parts = re.split(r"^  ([a-z-]+):\n", text, flags=re.M)
    return dict(zip(parts[1::2], parts[2::2], strict=True))


def test_host_18_publishes_only_main_and_only_after_all_checks() -> None:
    publish = jobs()["publish"]

    assert list(jobs()) == [*CHECKS, "publish"]
    needs = publish.partition("needs:\n")[2].partition("runs-on")[0]
    assert re.findall(r"- (\S+)", needs) == CHECKS
    # Without always() and the like, one red check skips the job.
    [condition] = re.findall(r"^    if: (.*)$", publish, flags=re.M)
    assert condition == "github.event_name == 'push' && github.ref == 'refs/heads/main'"
    assert "docker build" not in publish  # the tested image, not another one


def test_host_18_publish_checks_that_it_got_the_tested_file() -> None:
    publish = jobs()["publish"]

    assert "image: ${{ steps.image.outputs.sha256 }}" in jobs()["build"]
    assert "sha256sum image.tar.gz" in jobs()["build"]
    assert "SHA256: ${{ needs.build.outputs.image }}" in publish
    check = publish.index('"$SHA256  image.tar.gz" | sha256sum --check')
    assert check < publish.index("docker load")


def test_host_18_only_publishing_may_write() -> None:
    assert "permissions:\n  contents: read\n" in PIPELINE.partition("\njobs:")[0]
    assert "write" not in PIPELINE.partition("\njobs:")[0]
    for name, text in jobs().items():
        granted = re.findall(r"^      ([a-z-]+): write", text, flags=re.M)
        assert granted == (["packages", "id-token"] if name == "publish" else [])


def test_host_19_the_server_asks_for_this_workflow_on_main() -> None:
    proof = dict(zip(update.PROOF[::2], update.PROOF[1::2], strict=True))

    assert (PROJECT / ".github/workflows/pipeline.yml").is_file()
    assert proof == {
        "--certificate-identity": "https://github.com/moerwald/fitness-tracker"
        "/.github/workflows/pipeline.yml@refs/heads/main",
        "--certificate-oidc-issuer": "https://token.actions.githubusercontent.com",
        "--certificate-github-workflow-repository": "moerwald/fitness-tracker",
        "--certificate-github-workflow-ref": "refs/heads/main",
        "--certificate-github-workflow-trigger": "push",
    }
    assert update.REGISTRY_IMAGE == "ghcr.io/moerwald/fitness-tracker"
