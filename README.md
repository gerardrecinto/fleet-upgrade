# fleet-upgrade

**Live site: [https://gerardrecinto.github.io/fleet-upgrade/](https://gerardrecinto.github.io/fleet-upgrade/)**

Plan Kubernetes upgrades across many clusters and clouds. It splits a jump like 1.29 to 1.32 into one-minor hops, orders clusters into waves, keeps disaster-recovery pairs apart, and lists what blocks each cluster before anyone touches it. Python 3 standard library only.

```
python3 -m fleet_upgrade plan examples/fleet.json --target 1.31 --max-parallel 2
python3 -m fleet_upgrade plan examples/fleet.json --target 1.32     # exits 1 and names the blockers
```

```
BLOCKED 1.32 azure-prod-1: workloads still use flowcontrol.apiserver.k8s.io/v1beta3, removed in 1.32
BLOCKED 1.32 onprem-prod-1: calico 3.26 does not support 1.32
```

## Input

A JSON list of clusters: `name`, `cloud`, `region`, `env` (dev, stage, prod), `tier` (low or high, prod only), `version`, optional `pair` (its DR peer), `addons` (version and the Kubernetes minors it supports), and `apis_in_use` (apiVersions your workloads still use). See `examples/fleet.json`.

## How it plans

| Step | Rule |
|---|---|
| Hops | One minor version at a time, as Kubernetes requires |
| Waves | Canary (first dev cluster in each cloud), dev, stage, prod low tier, prod high tier |
| Wave size | At most `--max-parallel`. A cluster and its `pair` never share a wave, so a failover target stays up |
| Soak | 4, 8, 24, 48 and 72 hours between waves, by category, plus 2 hours of work per wave |
| Preflight | An apiVersion removed at or before the hop blocks the cluster. An add-on that does not list the hop blocks it |

Removed APIs checked: `policy/v1beta1` and `batch/v1beta1` (1.25), `autoscaling/v2beta2` (1.26), `flowcontrol.apiserver.k8s.io` `v1beta2` (1.29) and `v1beta3` (1.32), from the Kubernetes deprecation guide.

## Decisions

- **Canary per cloud, not one canary.** An upgrade can pass on one cloud's networking or CSI driver and break on another. It costs an extra early wave.
- **Soak grows toward production.** Problems that need load or time to show up are caught where they cost least. The cost is a long calendar time: the example takes 512 hours for two hops. Shorten the soaks if your signal is fast.
- **Pairs are never upgraded together.** If an upgrade goes wrong in one region, the other still serves. This lengthens the plan when many clusters are paired.
- **Blockers stop the plan, they do not skip the cluster.** A skipped cluster becomes a version-skew problem later. The tool exits 1 so a pipeline cannot start.
- **Checks are declared inputs.** The tool does not scan clusters. Feed `apis_in_use` from a scanner such as the API server audit log or a deprecation tool, and add-on support from vendor docs.

## Verified

`python3 -m pytest tests` (13 tests): hop splitting, canary choice, wave order, pair separation, wave size, removed APIs by version, add-on gaps, blocked exit codes, bad input, no-op. CI runs them.

Not verified: it has not driven a real upgrade. The fleet is invented.

Contributing: see [CONTRIBUTING.md](CONTRIBUTING.md). Good first issues are labelled.

MIT licensed.
