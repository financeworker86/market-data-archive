"""Complete a frozen daily CSV archive with just the missing JSDA publications."""
import csv
from datetime import date, timedelta
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

FILE = Path("Global/data/jgb_yield.csv")


def git(repo, *args):
    return subprocess.check_output(["git", "-C", repo, *args], text=True).strip()


def validate(proof):
    batch = date.fromisoformat(proof["batch"])
    cutoff = batch - timedelta(days=1)
    while cutoff.weekday() >= 5:
        cutoff -= timedelta(days=1)
    if (not re.fullmatch(r"[0-9a-f]{40}", proof["repair"])
            or not re.fullmatch(r"[0-9a-f]{40}", os.environ["BASE_SHA"])
            or not re.fullmatch(r"[0-9a-f]{64}", proof["sha256"])
            or not re.fullmatch(r"daily-[0-9]+-[0-9]+", os.environ["BATCH_KEY"])
            or not 1 <= batch.weekday() <= 5
            or proof["cutoff"] != cutoff.isoformat()
            or any(date.fromisoformat(d) > cutoff for d in [proof["latest"], *proof["missing"]])):
        raise ValueError("Invalid JGB recovery receipt")


def assemble(proof):
    sys.path.insert(0, str(Path("source/Global").resolve()))
    from verify_jgb_publication import complete, verify
    fixed = Path("repaired") / FILE
    raw = fixed.read_bytes()
    verify(raw, proof["latest"], proof["sha256"])
    target = Path("source") / FILE
    with target.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        fields = reader.fieldnames
        original = list(reader)
    with fixed.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        if reader.fieldnames != fields:
            raise ValueError("JGB schema changed")
        groups = {}
        for row in reader:
            if row["date"] <= proof["cutoff"]:
                groups.setdefault(row["date"], []).append(row)
    if not groups or max(groups) != proof["latest"]:
        raise ValueError("Latest known publication does not match the frozen batch cutoff")
    baseline = {}
    for row in original:
        baseline.setdefault(row["date"], []).append(row)
    if baseline and max(baseline) > proof["cutoff"]:
        raise ValueError("Frozen source already contains JGB dates beyond this batch")
    needed = (groups.keys() - baseline.keys()) | set(proof["missing"]) | {proof["latest"]}
    for day in needed:
        rows = groups.get(day, [])
        if not complete(rows):
            raise ValueError("Incomplete JSDA publication: " + day)
        if day in baseline and complete(baseline[day]) and baseline[day] != rows:
            raise ValueError("Conflicting pre-existing JSDA publication: " + day)
        baseline[day] = rows
    with target.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for day in sorted(baseline):
            writer.writerows(baseline[day])
    data = target.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    for day in sorted(needed):
        verify(data, day, digest)
    subprocess.run([sys.executable, ".github/scripts/tw_close.py", proof["cutoff"], "--verify-latest"],
                   cwd="source", check=True)


def csv_tree(repo, rev):
    files = {}
    for line in git(repo, "ls-tree", "-r", rev).splitlines():
        meta, path = line.split("\t", 1)
        if path.lower().endswith(".csv") and "listings" not in Path(path).name.lower():
            files[path] = meta.split()[2]
    return files


def publish(proof):
    repo = "archive"
    key = os.environ["BATCH_KEY"]
    ref = "refs/heads/recovered/" + key
    git(repo, "config", "user.name", "github-actions[bot]")
    git(repo, "config", "user.email", "41898282+github-actions[bot]@users.noreply.github.com")
    git(repo, "add", "-A", "--", ":(icase)*.csv")
    old = git(repo, "ls-remote", "origin", ref)
    if old:
        git(repo, "fetch", "--depth=1", "origin", ref)
        expected = csv_tree(repo, git(repo, "write-tree"))
        # This immutable snapshot was published before Kilambi joined the archive.
        if git(repo, "rev-parse", "FETCH_HEAD") == "12f0c644e89efff6716a7a3bac4c55faa3af69d9":
            expected.pop("Global/data/kilambi_bonds.csv", None)
        if csv_tree(repo, "FETCH_HEAD") != expected:
            raise ValueError("Existing recovery snapshot has different CSV contents")
        print("Verified recovery ref:", ref, old.split()[0])
        return
    git(repo, "commit", "--allow-empty", "-m", "Recover verified CSV archive " + proof["batch"],
        "-m", "Frozen-Source: " + os.environ["BASE_SHA"] + "\nJGB-Source: " + proof["repair"])
    head = git(repo, "rev-parse", "HEAD")
    # A historical repair is always addressable. Advance main only when its CSVs
    # would exactly match the current source and the archive has not moved.
    current = subprocess.check_output(["gh", "api", "repos/financeworker86/financial-data-pipeline/git/ref/heads/main",
                                       "--jq", ".object.sha"], text=True).strip()
    refs = ["HEAD:" + ref]
    if current == proof["repair"] and csv_tree(repo, head) == csv_tree("repaired", "HEAD"):
        if git(repo, "ls-remote", "origin", "refs/heads/main").split()[0] == git(repo, "rev-parse", "HEAD^"):
            refs.append("HEAD:refs/heads/main")
    git(repo, "push", "--atomic", "origin", *refs)
    if git(repo, "ls-remote", "origin", ref).split()[0] != head:
        raise ValueError("GitHub recovery ref failed readback")
    print("Verified recovery ref:", ref, head)


if __name__ == "__main__":
    {"validate": validate, "assemble": assemble, "publish": publish}[sys.argv[1]](json.loads(os.environ["RECEIPT"]))
