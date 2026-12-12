"""Offline partition/coverage controls, not hosted CI evidence."""
from copy import deepcopy
import pytest
from tools.ci import windows_parallel_topology as topology


def test_exact_stock_step_inventory():
    f=topology.read_fixture()
    assert sum(topology.OWNER_COUNTS.values())==189
    for owner, count in topology.OWNER_COUNTS.items():
        assert sorted(n for v in f["jobs"][owner].values() for n in v)==list(range(1,count+1))


@pytest.mark.parametrize("p,s", [(1,1),(2,2),(3,4),(4,8),(8,8)])
def test_comprehensive_partitions(p,s):
    f=topology.read_fixture()
    result=topology.layout(f,p,s)
    assert result["execution_authorized"] is False
    for key,scope in (("production","targets"),("samples","samples")):
        shards=result[key]["shards"]
        assert all(shards)
        assert sorted(x for shard in shards for x in shard)==sorted(f["scope"][scope])
    assert any({"candytron-bunt-mixed","theta"}<=set(shard) for shard in result["samples"]["shards"])
    assert result["dependencies"]["production-readback"]==["production-template"]
    assert result["dependencies"]["authoring-compact"]==["production-template","production-canonical"]
    assert result["dependencies"]["generated-ready"]==["native-generated"]
    assert result["dependencies"]["generated-runtime"]==["generated-ready"]
    assert "native-gpu" in result["dependencies"]["gpu-ready"]
    assert result["dependencies"]["gpu-runtime"]==["gpu-ready"]
    assert "production-ray-diagnostic" not in result["dependencies"]["ci-verdict"]
    assert result["conditional_pr_only_roles"]==["production-ray-diagnostic"]


@pytest.mark.parametrize("units,workers,weights", [
    (["a","a"],2,None),(["a","../b"],2,None),([],2,None),
    (["a"],0,None),(["a"],True,None),(["a"],2,{"a":0}),
    (["a","b"],2,{"a":1}),(["a"],2,{"a":float("nan")})
])
def test_bad_partition_rejected(units,workers,weights):
    with pytest.raises(ValueError):
        topology.partition(units,workers,weights=weights)


def test_weighted_affinity_and_nonempty_bounds():
    r=topology.partition(["a","b","c","d"],8,(("a","b"),),{"a":4,"b":5,"c":1,"d":2})
    assert r["effective"]==3 and ["a","b"] in r["shards"]
    assert sorted(r["relative_load"])==[1,2,9]
    with pytest.raises(ValueError):
        topology.partition(["a","b","c"],2,(("a","b"),("b","c")))


def test_historical_routes_are_not_silently_removed():
    f=deepcopy(topology.read_fixture())
    for key in ("historical_delivery","nw23"):
        f["scope"][key]=True
        with pytest.raises(ValueError):
            topology.layout(f)
        f["scope"][key]=False
    with pytest.raises(ValueError):
        topology.verify_stock(b"foreign",b"foreign",f)


def test_mutated_fixture_rejected(tmp_path):
    f=tmp_path/"fixture.json"
    f.write_bytes(topology.FIXTURE.read_bytes()+b"\n")
    with pytest.raises(ValueError,match="fixture changed"):
        topology.read_fixture(f)
