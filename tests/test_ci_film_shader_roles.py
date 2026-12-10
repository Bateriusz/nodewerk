"""Structural entry negatives; no synthetic dump is native shader evidence."""
from pathlib import Path
import sys

import pytest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"tools/ci"))
from film_shader_roles import entry_name, validate_entry


def dump(entry):
    name=entry.encode("ascii")
    return [b"; NumThreads=(8,8,1)", b"define void @"+name+b"() {",
            b"  ret void",b"}",b'!10 = !{void ()* @'+name+b', !"'+name+b'", null, !11, !12}']


@pytest.mark.parametrize("entry",["CSMain","FilmPrepare","FilmRefit"])
def test_entry_exact_name_and_metadata(entry):
    assert entry_name(entry)==entry.encode("ascii")
    validate_entry(dump(entry),entry)
    for other in ("CSMain","FilmPrepare","FilmRefit"):
        if other!=entry:
            with pytest.raises(ValueError,match="scheduled Common"):
                validate_entry(dump(other),entry)
            with pytest.raises(ValueError,match="multiple Common"):
                validate_entry(dump(entry)+dump(other)[1:],entry)
    good=dump(entry)
    for bad in (good+good[-1:],good[:1]+good[1:2]+good[1:],
                [line.replace(b"(8,8,1)",b"(1,1,1)") for line in good],
                [line.replace(b"null, !11",b"!99, !11") for line in good],
                [line.replace(b'!"'+entry.encode()+b'"',b'!"wrong"') for line in good]):
        with pytest.raises(ValueError):
            validate_entry(bad,entry)


@pytest.mark.parametrize("entry",["FilmGuides","FilmCompose","CSMain.*",None,True])
def test_entry_allowlist_is_closed(entry):
    with pytest.raises(ValueError,match="unsupported Common"):
        entry_name(entry)


def test_legacy_primary_negative_retains_diagnostic():
    with pytest.raises(ValueError,match="not the scheduled Common primary entry"):
        validate_entry(dump("FilmPrepare"),"CSMain")
