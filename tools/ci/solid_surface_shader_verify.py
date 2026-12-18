"""Independent, feature-only check of sealed Windows Common film entries against shipping source.

No producer-generated HLSL, downloaded executable, system DXC, or release
compiler override. The caller authenticates the exact source, cue, material,
root and scheduled slot first; pass its independent lowering, not its receipt.
This is program equality under one pinned cross-host pair, NOT byte/pixel parity.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
import hashlib
import io
import os
from pathlib import Path
import platform
import re
import signal
import struct
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.parse
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from offline_shader_pack import validate_dxil_container
from film_shader_roles import entry_name, validate_entry

URL = ("https://github.com/microsoft/DirectXShaderCompiler/releases/download/"
       "v1.8.2407/linux_dxc_2024_07_31.x86_64.tar.gz")
ARCHIVE_SIZE = 13222255
ARCHIVE_SHA256 = "b58725ac191df0686994fb9d54d27ee8dd3f180b023d562733112a499ea1195c"
MEMBERS = {
    "bin/dxc": (844656, "e48ba27c7e989726d1219b0b900b15eb1b99b669faa3905da3ffba46c52306a9"),
    "lib/libdxcompiler.so": (29506424, "da5e0cdfaabcc004b6e29231eec565249835412ad33654e074623d707b5ede11"),
    "lib/libdxil.so": (4795840, "52893d50f5e9f3eb7e40727735c15bbe5eb728b7cb68afd6d2d4b06e913de934"),
    "include/dxc/dxcapi.h": (53306, "165a39385bbd3c90203f2891af377bcc148275b5212769ad53591bc43e249f44"),
    "include/dxc/WinAdapter.h": (29249, "94ad84b7d83f50dd775ea09dbde81b287830a8119b47adafa9efbf7c496b5e3e"),
}
VERSION = b"libdxcompiler.so: 1.8(dev;4662-416fab6b); libdxil.so: 1.8\n"
IDENT = {"windows": b"dxcoob 1.8.2407.7 (416fab6b5)", "linux": b"dxc(private) 1.8.0.4662 (416fab6b5)"}
PARTS = (b"SFI0", b"ISG1", b"OSG1", b"PSV0", b"HASH", b"DXIL")


def need(condition, message):
    if not condition:
        raise ValueError(f"solid surface replay: {message}")


def sha(data):
    return hashlib.sha256(data).hexdigest()


class _ReleaseRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        url = urllib.parse.urlsplit(newurl)
        need(url.scheme == "https" and url.netloc in {
            "github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com",
        }, "unexpected DXC release redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_REPLAY_ARCHIVE = ContextVar("production_replay_archive", default=None)
_OWNED_GROUP = ContextVar("production_replay_owned_group", default=False)


@contextmanager
def shared_replay_archive(path, *, owned_group=False):
    """Private, same-verifier-attempt cache of official archive bytes only."""
    path = Path(path)
    need(path.is_absolute() and path.parent.is_dir() and path.parent.resolve() == path.parent
         and not path.is_symlink(), "invalid replay archive cache path")
    if owned_group:
        need(sys.platform == "linux" and os.getpgrp() == os.getpid(),
             "replay must inherit its private verifier process group")
    token = _REPLAY_ARCHIVE.set(path)
    group_token = _OWNED_GROUP.set(owned_group)
    try:
        yield
    finally:
        _OWNED_GROUP.reset(group_token)
        _REPLAY_ARCHIVE.reset(token)


def _official_archive_bytes(archive=None):
    if archive is None:
        opener = urllib.request.build_opener(_ReleaseRedirect())
        with opener.open(URL, timeout=30) as f:
            data = f.read(ARCHIVE_SIZE + 1)
    else:
        with Path(archive).open("rb") as f:  # Offline reproduction, SAME pin.
            data = f.read(ARCHIVE_SIZE + 1)
    need(len(data) == ARCHIVE_SIZE and sha(data) == ARCHIVE_SHA256,
         "unexpected official Linux DXC archive size/digest")
    return data


def _shared_archive_bytes(cache):
    # Only the trusted Linux verifier owns this scratch. Serialize acquisition,
    # atomically publish verified bytes, then independently check every read.
    import fcntl
    cache = Path(cache)
    need(cache.is_absolute() and cache.parent.resolve() == cache.parent
         and not cache.is_symlink(), "linked replay archive cache")
    with cache.with_suffix(".lock").open("a+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if cache.exists():
            return _official_archive_bytes(cache)
        data = _official_archive_bytes()
        fd, name = tempfile.mkstemp(prefix=".official-", dir=cache.parent)
        temporary = Path(name)
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
            temporary.chmod(0o400)
            os.replace(temporary, cache)
        finally:
            temporary.unlink(missing_ok=True)
        return data


def _install(root, archive, cache=None):
    data = (_shared_archive_bytes(cache) if archive is None and cache is not None
            else _official_archive_bytes(archive))
    found = set()
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as pkg:
        for member in pkg:
            name = member.name.removeprefix("./")
            if name not in MEMBERS:
                continue
            size, digest = MEMBERS[name]
            need(member.isfile() and member.size == size and name not in found,
                 "invalid DXC member type, size or repetition")
            found.add(name)
            with pkg.extractfile(member) as f:
                contents = f.read(size + 1)
            need(len(contents) == size and sha(contents) == digest, "DXC member digest mismatch")
            dst = root / name
            dst.parent.mkdir(parents=True, exist_ok=True)
            with dst.open("xb") as f:
                f.write(contents)
            dst.chmod(0o500 if name == "bin/dxc" else 0o400)
    need(found == set(MEMBERS), "missing DXC member")


def _layout(raw):
    # Check count before generic parsing: do not walk an untrusted offset table.
    need(len(raw) >= 56 and struct.unpack_from("<I", raw, 28) == (6,), "unexpected part count")
    stock = validate_dxil_container(raw, allow_test_container=False, reject_debug_reflection=True)
    need(stock["shader_model"] == "cs_6_0" and stock["feature_flags"] == 0, "unsupported Common shader")
    pos = 56
    parts = []
    for expected, offset in zip(PARTS, struct.unpack_from("<6I", raw, 32), strict=True):
        need(pos == offset and pos + 8 <= len(raw), "noncontiguous part or invalid offset")
        name, size = struct.unpack_from("<4sI", raw, pos)
        need(name == expected, "unknown, missing, reordered or duplicate part")
        start = pos + 8
        pos = start + size
        need(pos <= len(raw) and pos % 4 == 0, "invalid part length/alignment")
        parts.append(raw[start:pos])
    need(pos == len(raw), "trailing container bytes")
    dxil = parts[-1]
    need(len(dxil) >= 28, "truncated program")
    program, words, magic, version, offset, size = struct.unpack_from("<II4sIII", dxil)
    need((program, magic, version, offset) == (0x50060, b"DXIL", 0x100, 16)
         and words * 4 == len(dxil), "unexpected program header/version")
    end = 24 + size
    need(dxil[24:28] == b"BC\xc0\xde" and 0 <= len(dxil) - end < 4 and not any(dxil[end:]),
         "invalid bitcode extent, padding or magic")
    # DXC HASH is MD5 over the exact bitcode. This is format verification,
    # never artifact authentication. Normal signed validation is also required.
    digest = hashlib.md5(dxil[24:end], usedforsecurity=False).digest()
    need(parts[-2] == bytes(4) + digest, "shader HASH flags/digest mismatch")
    return tuple(parts[:4]), digest.hex().encode("ascii")


def _program(dump, role, digest, entry_point="CSMain", *, layered_compositor=False):
    # Operate on raw bytes. Do not normalize whitespace, line endings, LLVM
    # instruction spelling, unknown metadata, comments, buffers or resources.
    lines = dump.split(b"\n")
    root = [line for line in lines if line.startswith(b"!llvm.ident")]
    need(len(root) == 1, "missing or repeated llvm.ident")
    match = re.fullmatch(rb"!llvm\.ident = !\{(![0-9]+)\}", root[0])
    need(match, "unexpected llvm.ident shape")
    ident = match.group(1)
    leaf = ident + b' = !{!"' + IDENT[role] + b'"}'
    need(lines.count(leaf) == 1, "unexpected compiler identity")
    need(len(re.findall(re.escape(ident) + rb"(?![0-9])", dump)) == 2,
         "compiler attribution leaf is shared or repeated")
    hline = b"; shader hash: " + digest
    need([line for line in lines if line.startswith(b"; shader hash:")] == [hline],
         "disassembled digest differs from checked container")
    validate_entry(lines, entry_point, layered_compositor=layered_compositor)
    lines[lines.index(leaf)] = ident + b' = !{!"pinned compiler pair"}'
    lines[lines.index(hline)] = b"; shader hash: checked against own bitcode"
    return b"\n".join(lines)


def _limits():
    # Verification-worker liveness, not artistic/ABI limits. Do not write a
    # core (may contain unrelated runner state); parse hostile input out of process.
    import resource
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_FSIZE, (256 << 20, 256 << 20))
    resource.setrlimit(resource.RLIMIT_AS, (4 << 30, 4 << 30))


class SolidSurfaceReplay:
    """One verifier invocation; no work on entry or for unpatterned footage."""

    def __init__(self, *, archive=None, expires=None):
        self.archive = archive
        self.archive_cache = _REPLAY_ARCHIVE.get() if archive is None else None
        self.expires = expires
        self.temp = None
        self.tool_ready = False
        self.compiled = {}
        self.compile_count = 0
        self.checked_slots = 0
        self.started = None
        self.peak_child_kib = 0

    def __enter__(self):
        return self

    def __exit__(self, *_):
        if self.temp is not None:
            self.temp.cleanup()
        self.compiled.clear()
        self.temp = None
        self.tool_ready = False

    def metrics(self):
        return {"distinct_compiles": self.compile_count, "matched_slots": self.checked_slots,
                "wall_seconds_since_first_replay": round(time.monotonic() - self.started, 3) if self.started is not None else 0,
                "peak_single_tool_rss_kib": self.peak_child_kib}

    def _run(self, args):
        # No shell, user config/PATH search, external include dirs or inherited
        # library/DXC overrides. Only these pinned libraries are shipped into
        # the private tool root. Trusted system compiler is only for the reader.
        env = {"PATH": "/usr/bin:/bin", "LC_ALL": "C", "TMPDIR": str(self.work),
               "LD_LIBRARY_PATH": str(self.root / "lib")}
        with tempfile.TemporaryFile(dir=self.work) as out, tempfile.TemporaryFile(dir=self.work) as err:
            started = time.monotonic()
            deadline = started + 90
            if self.expires is not None:
                need(started < self.expires, "verification deadline expired before launch")
                deadline = min(deadline, self.expires)
            try:
                with subprocess.Popen(args, cwd=self.work, env=env, stdin=subprocess.DEVNULL,
                                      stdout=out, stderr=err, preexec_fn=_limits,
                                      start_new_session=not _OWNED_GROUP.get()) as p:
                    while True:
                        pid, status, usage = os.wait4(p.pid, os.WNOHANG)
                        if pid:
                            p.returncode = os.waitstatus_to_exitcode(status)
                            self.peak_child_kib = max(self.peak_child_kib, usage.ru_maxrss)
                            break
                        left = deadline - time.monotonic()
                        if left <= 0:
                            if _OWNED_GROUP.get():
                                # The failed worker is retired with its entire group
                                # by the controller. Never create an escaping session.
                                p.kill()
                            else:
                                os.killpg(p.pid, signal.SIGKILL)
                            raise subprocess.TimeoutExpired(args, deadline - started)
                        time.sleep(min(0.01, left))
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise ValueError(f"solid surface replay: {Path(args[0]).name} failed to run") from exc
            if self.expires is not None:
                need(time.monotonic() < self.expires, "verification deadline expired during tool invocation")
            err.seek(0)
            # Do not publish arbitrary contents from a malformed download.
            need(p.returncode == 0 and not err.read(1),
                 f"{Path(args[0]).name} failed or emitted diagnostics (exit {p.returncode})")
            out.seek(0)
            return out.read()

    def _setup(self):
        if self.tool_ready:
            return
        need(platform.system() == "Linux" and platform.machine() == "x86_64",
             "pinned proof requires Linux x86_64")
        self.started = time.monotonic()
        if _OWNED_GROUP.get():
            # Parent owns the private TMPDIR and removes it only after
            # confirmed group retirement, not during failed worker unwinding.
            self.root = Path(tempfile.mkdtemp(prefix="solid-surface-proof-"))
        else:
            self.temp = tempfile.TemporaryDirectory(prefix="solid-surface-proof-")
            self.root = Path(self.temp.name)
        self.work = self.root / "work"
        self.work.mkdir()
        if self.expires is None and self.archive_cache is None:
            _install(self.root, self.archive)
        else:
            # Include download, redirects, decompression and digest checking in
            # the same absolute clock. A socket read timeout alone does not
            # constrain a slow stream. The installer gets no user startup code.
            install = ("import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]); "
                       "from solid_surface_shader_verify import _install; "
                       "_install(Path(sys.argv[2]), sys.argv[3] or None, sys.argv[4] or None)")
            archive = str(Path(self.archive).resolve()) if self.archive is not None else ""
            cache = str(self.archive_cache) if self.archive_cache is not None else ""
            need(self._run([sys.executable, "-I", "-S", "-B", "-c", install,
                            Path(__file__).resolve().parent, self.root, archive, cache]) == b"",
                 "unexpected installer output")
        self.dxc = self.root / "bin/dxc"
        self.validator = self.root / "validate-dxil"
        need(self._run([self.dxc, "--version"]) == VERSION, "unexpected DXC version")
        need(self._run(["/usr/bin/g++", "-std=c++17", "-O2", "-Wall", "-Wextra", "-Werror",
                        "-isystem", self.root / "include", Path(__file__).with_name("solid_surface_dxil_validator.cc").resolve(),
                        "-L", self.root / "lib", "-ldxcompiler", "-o", self.validator]) == b"",
             "unexpected validator build output")
        self.tool_ready = True

    def _signature(self, raw, path, role, layout, entry_point, *, layered_compositor):
        parts, digest = layout
        path.write_bytes(raw)
        need(self._run([self.validator, path]) == b"", "unexpected native validator output")
        return parts, _program(self._run([self.dxc, "-dumpbin", path]), role, digest, entry_point,
                               layered_compositor=layered_compositor)

    def verify(self, *, hlsl: str, slot: int, actual_dxil: bytes, entry_point: str = "CSMain"):
        """Check each sealed slot, including repeated uses of a compiled source."""
        return self._verify(hlsl, slot, actual_dxil, entry_point, layered_compositor=False)

    def verify_layered_compositor(self, *, hlsl: str, slot: int, actual_dxil: bytes):
        """Check the single fixed FilmCompose role derived by the layered fixture."""
        return self._verify(hlsl, slot, actual_dxil, "FilmCompose", layered_compositor=True)

    def _verify(self, hlsl, slot, actual_dxil, entry_point, *, layered_compositor):
        need(type(slot) is int and slot >= 0 and type(hlsl) is str and hlsl
             and type(actual_dxil) is bytes, "invalid entry/source/slot")
        # Gate the exact entry before provisioning or parsing untrusted bytes.
        entry_name(entry_point, layered_compositor=layered_compositor)
        layout = _layout(actual_dxil)
        self._setup()
        key = slot, hlsl, entry_point
        if key not in self.compiled:
            stem = f"shader-{slot}"
            path = self.work / (stem + ".dxil")
            path.unlink(missing_ok=True)
            (self.work / (stem + ".hlsl")).write_bytes(hlsl.encode("utf-8"))
            need(self._run([self.dxc, "-T", "cs_6_0", "-E", entry_point, "-HV", "2021", "-O2",
                            "-Qstrip_reflect", "-Qstrip_debug", "-Fo", path.name, stem + ".hlsl"]) == b"",
                 "compiler emitted diagnostics")
            expected = path.read_bytes()
            self.compiled[key] = (self._signature(expected, path, "linux", _layout(expected), entry_point,
                                                  layered_compositor=layered_compositor), sha(expected))
            self.compile_count += 1
        signature, linux_sha = self.compiled[key]
        actual = self._signature(actual_dxil, self.work / "sealed.dxil", "windows", layout, entry_point,
                                 layered_compositor=layered_compositor)
        label = "primary" if entry_point == "CSMain" else entry_point
        need(signature == actual, f"sealed {label} differs from independently compiled program")
        self.checked_slots += 1
        return {"windows_dxil_sha256": sha(actual_dxil), "linux_dxil_sha256": linux_sha,
                "canonical_ir_sha256": sha(signature[1])}
