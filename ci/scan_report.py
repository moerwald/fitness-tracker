"""Judge a JSON report of Trivy (PIPELINE-10).

    python3 ci/scan_report.py report.json lang-pkgs [os-pkgs]

Fails for a "high" or "critical" problem that has a fixed version, also for one
without a level yet (Trivy: UNKNOWN), for any password, key or token, and for a
system that gets no security updates any more. Everything else is shown as a
warning. The further
arguments are the kinds of packages that must have been scanned, so that a scan
that looked at nothing does not pass.
"""

import json
import os
import sys
from typing import Any

BLOCKING = ("UNKNOWN", "HIGH", "CRITICAL")


def findings(report: dict[str, Any]) -> tuple[list[str], list[str]]:
    """What fails the check, and what is only a warning."""
    errors: list[str] = []
    warnings: list[str] = []
    system = report.get("Metadata", {}).get("OS", {})
    if system.get("EOSL"):
        errors.append(
            f"{system.get('Family')} {system.get('Name')} gets no security updates"
            " any more: use a newer base image."
        )
    for result in report.get("Results", []):
        for found in result.get("Vulnerabilities", []):
            fixed = found.get("FixedVersion")
            text = (
                f"{found['Severity']} {found['VulnerabilityID']} in {found['PkgName']}"
                f" {found['InstalledVersion']}, "
                + (f"fixed in {fixed}" if fixed else "no fixed version")
            )
            blocks = fixed and found["Severity"] in BLOCKING
            (errors if blocks else warnings).append(text)
        for found in result.get("Secrets", []):
            errors.append(f"Secret ({found['Title']}) in {result['Target']}")
    return sorted(set(errors)), sorted(set(warnings))


def annotate(level: str, text: str) -> None:
    """A message that GitHub shows on the run. The text is from outside."""
    text = text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    print(f"::{level}::{text}")


def main(path: str, *expected: str) -> int:
    with open(path, encoding="utf-8") as file:
        report = json.load(file)

    scanned = {r.get("Class") for r in report.get("Results", []) if r.get("Packages")}
    if missing := set(expected) - scanned:
        annotate("error", f"Nothing was scanned for: {', '.join(sorted(missing))}")
        return 1

    errors, warnings = findings(report)
    print(f"{len(errors)} problems fail the check, {len(warnings)} are warnings.")
    # GitHub shows only the first few annotations; the summary has all of them.
    if warnings:
        annotate("warning", f"{len(warnings)} known problems, see the run summary.")
    for level, texts in (("error", errors), ("warning", warnings)):
        for text in texts:
            annotate(level, text)

    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a", encoding="utf-8") as file:
            for title, texts in (("Failures", errors), ("Warnings", warnings)):
                lines = "".join(f"    {text}\n" for text in texts) or "    none\n"
                file.write(f"### {title}\n\n{lines}\n")
    return 1 if errors else 0


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    sys.exit(main(*sys.argv[1:]))
