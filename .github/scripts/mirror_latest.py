"""Mirror tracked market CSVs from one immutable source revision into archive main."""
import json
import os
import re
from pathlib import PurePosixPath
import subprocess
import tempfile

SOURCE = "repos/financeworker86/financial-data-pipeline"
ROOTS = ("data/", "Global/data/")


def managed(path):
    return (path.startswith(ROOTS) and path.lower().endswith(".csv")
            and "listings" not in PurePosixPath(path).name.lower())


def git(*args, data=None):
    return subprocess.check_output(["git", *args], input=data)


def api(path):
    return json.loads(subprocess.check_output(["gh", "api", SOURCE + path]))


def source_tree(commit):
    tree = api("/git/trees/" + commit + "?recursive=1")
    if tree["truncated"]:
        raise ValueError("Incomplete source tree")
    files = {}
    for entry in tree["tree"]:
        path = entry["path"]
        if managed(path):
            if entry["mode"] not in ("100644", "100755") or entry["type"] != "blob":
                raise ValueError("Unexpected source entry: " + path)
            files[path] = (entry["mode"], entry["sha"])
    if any(not any(p.startswith(root) for p in files) for root in ROOTS):
        raise ValueError("Empty source market directory")
    return files


def archive_tree(ref):
    files = {}
    for entry in git("ls-tree", "-rz", ref, "--", "data", "Global/data").split(b"\0"):
        if entry:
            metadata, raw_path = entry.split(b"\t", 1)
            mode, kind, oid = metadata.decode().split()
            path = raw_path.decode()
            if managed(path):
                files[path] = (mode, oid)
    return files


def import_blob(oid):
    # Stream large CSVs directly into Git; verify the received bytes before staging.
    with tempfile.TemporaryFile() as raw:
        subprocess.run(["gh", "api", "-H", "Accept: application/vnd.github.raw+json",
                        SOURCE + "/git/blobs/" + oid], stdout=raw, check=True)
        raw.seek(0)
        actual = subprocess.check_output(["git", "hash-object", "-w", "--stdin"], stdin=raw).decode().strip()
    if actual != oid:
        raise ValueError("Downloaded CSV does not match GitHub blob " + oid)


def latest():
    return api("/git/ref/heads/main")["object"]["sha"]


def synchronize():
    pinned = os.getenv("MIRROR_SOURCE", "")
    batch = os.getenv("MIRROR_BATCH", "")
    if (pinned and not re.fullmatch(r"[a-f0-9]{40}", pinned)) or (
            batch and (not pinned or not re.fullmatch(r"mirror-[0-9]+-[0-9]+", batch))):
        raise ValueError("Invalid mirror source or batch")
    for _ in range(3):
        git("fetch", "--no-tags", "origin", "refs/heads/main")
        base = git("rev-parse", "FETCH_HEAD").decode().strip()
        commit = pinned or latest()
        wanted, previous = source_tree(commit), archive_tree(base)

        def still_current():
            # A queued notification may never publish a different, unverified CSV tree.
            head = latest()
            if head == commit:
                return True
            if not pinned:
                return False
            if source_tree(head) != wanted:
                raise RuntimeError("Source data superseded; wait for the new verified notification")
            return True  # Only non-market paths changed after the comparison.

        if pinned:
            still_current()
        git("read-tree", base)
        changed = [p for p in wanted if wanted[p] != previous.get(p)]
        removed = previous.keys() - wanted.keys()
        records = []
        for path in sorted(removed):
            records.append("0 " + "0" * 40 + "\t" + path)
        for path in changed:
            mode, blob = wanted[path]
            import_blob(blob)
            records.append(mode + " " + blob + "\t" + path)
        if records:
            git("update-index", "-z", "--index-info", data=("\0".join(records) + "\0").encode())
        tree = git("write-tree").decode().strip()
        if archive_tree(tree) != wanted:
            raise ValueError("Prepared archive does not match the source manifest")
        if not still_current():
            continue
        if records:
            message = "Sync latest market CSVs\n\nSource-Repository: financeworker86/financial-data-pipeline\nSource-Commit: " + commit
            target = git("commit-tree", tree, "-p", base, "-m", message).decode().strip()
            result = subprocess.run(["git", "push", "origin", target + ":refs/heads/main"])
            if result.returncode and git("ls-remote", "origin", "refs/heads/main").decode().split()[0] == base:
                raise RuntimeError("Archive push failed")
        git("fetch", "--no-tags", "origin", "refs/heads/main")
        archive = git("rev-parse", "FETCH_HEAD").decode().strip()
        if archive_tree(archive) == wanted and still_current():
            report = f"Source {commit}; archive {archive}; verified {len(wanted)} CSVs; changed {len(changed)}, removed {len(removed)}"
            print(report)
            with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as summary:
                print(report, file=summary)
            return
    raise RuntimeError("Source or archive moved during three verification attempts")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        os.environ["GIT_INDEX_FILE"] = os.path.join(temp, "mirror.index")
        synchronize()
