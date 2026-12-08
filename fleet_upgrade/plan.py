"""Upgrade planning for a fleet of clusters.

Kubernetes upgrades one minor version at a time, so 1.29 to 1.32 is three hops. For each hop the plan
orders clusters into waves (canary, dev, stage, prod low tier, prod high tier), keeps disaster-recovery
pairs out of the same wave, and lists what blocks each cluster before anyone touches it."""

# apiVersion -> minor version that removed it (Kubernetes deprecation guide)
REMOVED_IN = {
    "policy/v1beta1": (1, 25),
    "batch/v1beta1": (1, 25),
    "autoscaling/v2beta2": (1, 26),
    "flowcontrol.apiserver.k8s.io/v1beta2": (1, 29),
    "flowcontrol.apiserver.k8s.io/v1beta3": (1, 32),
}

# wave category -> hours to watch before the next wave starts
SOAK_HOURS = {"canary": 4, "dev": 8, "stage": 24, "prod-low": 48, "prod-high": 72}
ORDER = ["canary", "dev", "stage", "prod-low", "prod-high"]
WAVE_WORK_HOURS = 2  # time to run the upgrade itself in a wave


def parse(v):
    try:
        major, minor = v.split(".")
        return int(major), int(minor)
    except ValueError:
        raise ValueError(f"version {v!r} must look like 1.30")


def fmt(v):
    return f"{v[0]}.{v[1]}"


def _category(c, canaries):
    if c["name"] in canaries:
        return "canary"
    if c["env"] == "dev":
        return "dev"
    if c["env"] == "stage":
        return "stage"
    if c["env"] == "prod":
        return "prod-high" if c.get("tier") == "high" else "prod-low"
    raise ValueError(f"{c['name']}: env must be dev, stage or prod")


def pick_canaries(clusters):
    """The first dev cluster in each cloud takes the upgrade first."""
    seen, out = set(), set()
    for c in sorted(clusters, key=lambda c: c["name"]):
        if c["env"] == "dev" and c["cloud"] not in seen:
            seen.add(c["cloud"])
            out.add(c["name"])
    return out


def preflight(cluster, hop):
    """Reasons this cluster cannot move to `hop` yet."""
    why = []
    for api in cluster.get("apis_in_use", []):
        gone = REMOVED_IN.get(api)
        if gone and gone <= hop:
            why.append(f"workloads still use {api}, removed in {fmt(gone)}")
    for name, a in sorted(cluster.get("addons", {}).items()):
        if fmt(hop) not in a.get("supports", []):
            why.append(f"{name} {a.get('version', '?')} does not support {fmt(hop)}")
    return why


def _chunk(members, max_parallel):
    """Split into waves of at most max_parallel with no DR pair together."""
    waves = []
    for c in members:
        placed = False
        for w in waves:
            clash = any(o["name"] == c.get("pair") or o.get("pair") == c["name"] for o in w)
            if len(w) < max_parallel and not clash:
                w.append(c)
                placed = True
                break
        if not placed:
            waves.append([c])
    return waves


def plan(fleet, target, max_parallel=2):
    clusters = fleet["clusters"]
    names = [c["name"] for c in clusters]
    if len(set(names)) != len(names):
        raise ValueError("cluster names must be unique")
    tgt = parse(target)
    low = min(parse(c["version"]) for c in clusters)
    if tgt <= low and all(parse(c["version"]) >= tgt for c in clusters):
        return {"target": target, "hops": [], "blocked": False, "hours": 0, "note": "every cluster is already at or past the target"}
    if max_parallel < 1:
        raise ValueError("max_parallel must be at least 1")
    for c in clusters:
        if parse(c["version"])[0] != tgt[0]:
            raise ValueError(f"{c['name']}: major version differs from the target")
    canaries = pick_canaries(clusters)
    state = {c["name"]: parse(c["version"]) for c in clusters}
    hops, blocked, hours = [], False, 0
    for minor in range(low[1] + 1, tgt[1] + 1):
        hop = (tgt[0], minor)
        moving = [c for c in clusters if state[c["name"]] < hop]
        if not moving:
            continue
        waves = []
        for cat in ORDER:
            members = sorted((c for c in moving if _category(c, canaries) == cat), key=lambda c: c["name"])
            for chunk in _chunk(members, max_parallel):
                items = []
                for c in chunk:
                    why = preflight(c, hop)
                    blocked = blocked or bool(why)
                    items.append({"cluster": c["name"], "cloud": c["cloud"], "region": c.get("region", ""), "from": fmt(state[c["name"]]), "blockers": why})
                waves.append({"category": cat, "clusters": items, "soak_hours": SOAK_HOURS[cat]})
                hours += WAVE_WORK_HOURS + SOAK_HOURS[cat]
        for c in moving:
            state[c["name"]] = hop
        hops.append({"to": fmt(hop), "waves": waves})
    return {"target": target, "hops": hops, "blocked": blocked, "hours": hours}


def blockers(result):
    out = []
    for h in result["hops"]:
        for w in h["waves"]:
            for c in w["clusters"]:
                for b in c["blockers"]:
                    out.append((h["to"], c["cluster"], b))
    return out
