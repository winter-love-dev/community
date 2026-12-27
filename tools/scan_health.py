"""EXT-CATALOG-01 C20. Warn when consecutive scheduled checks did not run."""
import datetime as dt
import json
import os
import subprocess
import sys


def summary(data, now):
    rows = sorted((r for r in data["workflow_runs"] if r["event"] == "schedule"
                   and r["status"] == "completed"), key=lambda r: r["run_number"], reverse=True)
    if not rows:
        return True, "No completed scheduled scan was found. Check the scan schedule."
    last = rows[0]
    skipped = 0
    for run in rows:
        if run["conclusion"] != "skipped":
            break
        skipped += 1
    info = []
    if skipped >= 3:
        info.append(f"At least {skipped} consecutive scheduled scans were skipped. "
                    "Check AOP_REPO and the stable Linux checker, then run a manual dry run.")
    age = now - dt.datetime.fromisoformat(last["created_at"].replace("Z", "+00:00"))
    if age > dt.timedelta(hours=36):
        info.append("No completed scheduled scan in 36 hours. Check the schedule and runner queue.")
    if last["conclusion"] not in ("success", "skipped"):
        info.append("The last scheduled scan did not succeed. Inspect its run before publishing.")
    if info:
        return True, " ".join(info)
    if skipped:
        return False, f"Scheduled scans skipped since the previous result: {skipped}."
    return False, "The latest scheduled scan succeeded."


def main(repository):
    route = f"repos/{repository}/actions/workflows/scan.yml/runs?event=schedule&per_page=30"
    data = subprocess.check_output(["gh", "api", route], timeout=30)
    warning, text = summary(json.loads(data), dt.datetime.now(dt.timezone.utc))
    print(("::warning title=Catalog scan health::" if warning else "") + text)
    if "GITHUB_STEP_SUMMARY" in os.environ:
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as output:
            print("## Catalog scan health\n\n" + text, file=output)


if __name__ == "__main__":
    main(sys.argv[1])
