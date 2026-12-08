import json

import pytest

from fleet_upgrade import cli, plan

FLEET = json.load(open("examples/fleet.json"))


def waves(result):
    return [[c["cluster"] for c in w["clusters"]] for h in result["hops"] for w in h["waves"]]


def test_one_hop_per_minor_version():
    r = plan.plan(FLEET, "1.31")
    assert [h["to"] for h in r["hops"]] == ["1.30", "1.31"]


def test_a_cluster_only_moves_when_it_is_behind_the_hop():
    r = plan.plan(FLEET, "1.31")
    first = {c["cluster"] for w in r["hops"][0]["waves"] for c in w["clusters"]}
    assert "gcp-dev-1" not in first and "azure-prod-1" not in first  # already on 1.30
    for h in r["hops"]:
        for w in h["waves"]:
            for c in w["clusters"]:
                assert plan.parse(c["from"]) < plan.parse(h["to"])


def test_every_cluster_reaches_the_target_exactly_once_per_hop():
    r = plan.plan(FLEET, "1.31")
    for h in r["hops"]:
        names = [c["cluster"] for w in h["waves"] for c in w["clusters"]]
        assert len(names) == len(set(names))
    final = {c["name"]: plan.parse(c["version"]) for c in FLEET["clusters"]}
    for h in r["hops"]:
        for w in h["waves"]:
            for c in w["clusters"]:
                final[c["cluster"]] = plan.parse(h["to"])
    assert set(final.values()) == {(1, 31)}


def test_waves_go_canary_then_dev_then_stage_then_prod():
    order = [w["category"] for w in plan.plan(FLEET, "1.30")["hops"][0]["waves"]]
    ranks = [plan.ORDER.index(c) for c in order]
    assert ranks == sorted(ranks)
    assert order[0] == "canary" and order[-1] == "prod-high"


def test_one_canary_per_cloud_is_the_first_dev_cluster():
    assert plan.pick_canaries(FLEET["clusters"]) == {"aws-dev-1", "azure-dev-1", "gcp-dev-1"}


def test_dr_pairs_never_share_a_wave():
    for parallel in (1, 2, 5):
        for w in waves(plan.plan(FLEET, "1.31", parallel)):
            assert not ({"aws-prod-west", "aws-prod-east"} <= set(w))
            assert not ({"azure-prod-1", "azure-prod-2"} <= set(w))


def test_wave_size_never_exceeds_max_parallel():
    for parallel in (1, 2, 3):
        assert all(len(w) <= parallel for w in waves(plan.plan(FLEET, "1.32", parallel)))


def test_removed_api_blocks_only_from_the_version_that_removes_it():
    c = {"apis_in_use": ["flowcontrol.apiserver.k8s.io/v1beta3"]}
    assert plan.preflight(c, (1, 31)) == []
    assert "removed in 1.32" in plan.preflight(c, (1, 32))[0]
    assert plan.preflight({"apis_in_use": ["policy/v1beta1"]}, (1, 25))


def test_addon_support_gap_blocks_and_names_the_addon():
    c = {"addons": {"calico": {"version": "3.26", "supports": ["1.30"]}}}
    assert plan.preflight(c, (1, 31)) == ["calico 3.26 does not support 1.31"]


def test_blockers_make_the_plan_blocked_and_the_cli_exit_nonzero(capsys):
    assert plan.plan(FLEET, "1.31")["blocked"] is False
    r = plan.plan(FLEET, "1.32")
    assert r["blocked"] and {b[1] for b in plan.blockers(r)} == {"azure-prod-1", "onprem-prod-1"}
    assert cli.main(["plan", "examples/fleet.json", "--target", "1.32"]) == 1
    assert "BLOCKED 1.32 azure-prod-1" in capsys.readouterr().out
    assert cli.main(["plan", "examples/fleet.json", "--target", "1.31"]) == 0


def test_already_at_target_is_a_no_op():
    r = plan.plan({"clusters": [{"name": "a", "cloud": "aws", "env": "dev", "version": "1.31"}]}, "1.30")
    assert r["hops"] == [] and not r["blocked"]


def test_bad_input_is_a_clear_error(capsys):
    with pytest.raises(ValueError):
        plan.parse("v1.30")
    with pytest.raises(ValueError):
        plan.plan({"clusters": [{"name": "a", "cloud": "x", "env": "qa", "version": "1.29"}]}, "1.30")
    with pytest.raises(ValueError):
        plan.plan({"clusters": [{"name": "a", "cloud": "x", "env": "dev", "version": "1.29"}] * 2}, "1.30")
    assert cli.main(["plan", "missing.json", "--target", "1.30"]) == 2
    assert "error:" in capsys.readouterr().err


def test_hours_add_work_and_soak_per_wave():
    r = plan.plan({"clusters": [{"name": "a", "cloud": "aws", "env": "dev", "version": "1.29"}]}, "1.30")
    assert r["hours"] == plan.WAVE_WORK_HOURS + plan.SOAK_HOURS["canary"]
