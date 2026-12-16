"""Short-lived literal Git object transport for immutable catalog metadata."""
import hashlib
import os
import re
import subprocess

OID = re.compile(r"[0-9a-f]{40}")
CHUNK = 1 << 20


def literal_eligible(root):
    # Observe the caller's normalized view afresh, including an empty custom
    # namespace. An uncertain probe retains the historical caller semantics.
    if "GIT_REPLACE_REF_BASE" in os.environ:
        return False
    try:
        result = subprocess.run(
            ["git", "--no-replace-objects", "for-each-ref", "--count=1",
             "--format=%(objectname)", "refs/replace/"], cwd=root,
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            check=False)
    except OSError:
        return False
    return result.returncode == 0 and result.stdout == b"" and result.stderr == b""


def literal_git(root, *args):
    return subprocess.check_output(["git", "--no-replace-objects", *args], cwd=root)


class LiteralBlobs:
    """One lazy child, owned by its caller's existing process-tree deadline."""
    def __init__(self, root):
        self.root = root
        self.command = ["git", "--no-replace-objects", "cat-file", "--batch"]
        self.process = None

    def __enter__(self):
        return self.read

    def read(self, oid):
        if not isinstance(oid, str) or OID.fullmatch(oid) is None:
            raise ValueError("invalid literal catalog blob identity")
        if self.process is None:
            self.process = subprocess.Popen(self.command, cwd=self.root,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=None)
        process = self.process
        process.stdin.write(oid.encode("ascii") + b"\n")
        process.stdin.flush()
        header = process.stdout.readline(128)
        match = re.fullmatch(rb"([0-9a-f]{40}) blob (0|[1-9][0-9]*)\n", header)
        if match is None or match[1] != oid.encode("ascii"):
            raise ValueError("invalid literal catalog blob header: " + oid)
        remaining = int(match[2])
        digest = hashlib.sha1(b"blob " + match[2] + b"\0")
        payload = bytearray()
        while remaining:
            chunk = process.stdout.read(min(CHUNK, remaining))
            if not chunk or len(chunk) > remaining:
                raise ValueError("incomplete literal catalog blob: " + oid)
            payload.extend(chunk)
            digest.update(chunk)
            remaining -= len(chunk)
        if process.stdout.read(1) != b"\n" or digest.hexdigest() != oid:
            raise ValueError("invalid literal catalog blob payload: " + oid)
        return bytes(payload)

    def _abort(self):
        # Preserve the first read/parser fault. The outer owner still refuses
        # success and retires the whole process tree if OS cleanup itself fails.
        process = self.process
        try:
            if process.poll() is None:
                process.kill()
        except BaseException:
            pass
        for stream in (process.stdin, process.stdout):
            try:
                stream.close()
            except BaseException:
                pass
        try:
            process.wait()
        except BaseException:
            pass

    def __exit__(self, kind, value, traceback):
        if self.process is None:
            return False
        if kind is not None:
            self._abort()
            return False
        process = self.process
        try:
            process.stdin.close()
            if process.stdout.read(1):
                raise ValueError("unexpected literal catalog blob output")
            code = process.wait()
            if code:
                raise subprocess.CalledProcessError(code, self.command)
            process.stdout.close()
        except BaseException:
            self._abort()
            raise
        return False
