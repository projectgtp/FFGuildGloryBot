"""Push one local file to projectgtp/FFGuildGloryBot main via create_or_update_file.
Usage: push-one-file.py <repo-path> <local-path> <message> [sha]
Reads the file, calls the github CLI, prints the result JSON.

Audit B (2026-12-09): the argv parsing used to run at import time, so
`import push-one-file` (or any tool that imports every module, e.g. a
suite-wide import check) crashed with IndexError before any code ran.
All work is now in main(), guarded by __main__.
"""
import json, subprocess, sys


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) < 3:
        print("Usage: push-one-file.py <repo-path> <local-path> <message> [sha]",
              file=sys.stderr)
        return 2
    repo_path, local_path, message = argv[0], argv[1], argv[2]
    sha = argv[3] if len(argv) > 3 else None
    with open(local_path, "r", encoding="utf-8") as f:
        content = f.read()
    args = {
        "owner": "projectgtp",
        "repo": "FFGuildGloryBot",
        "path": repo_path,
        "content": content,
        "message": message,
        "branch": "main",
    }
    if sha:
        args["sha"] = sha
    p = subprocess.run(
        ["/opt/hatch/bin/github", "call-tool", "--name", "create_or_update_file",
         "--arguments-json", json.dumps(args)],
        capture_output=True, text=True, timeout=300)
    print("STDOUT:", p.stdout[:2000])
    print("STDERR:", p.stderr[:500])
    print("RC:", p.returncode)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
