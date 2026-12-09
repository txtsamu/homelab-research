# OpenObserve archive (2026-12-09)

Everything worth keeping from the 37-hour OpenObserve v1.2.0 trial on k3s `home`, removed 2026-12-09.

- `dashboards/` - all 9 OO dashboards exported through `/api/default/dashboards` just before deletion. OO had no alerts, destinations, pipelines or functions, so this is the complete state.
- `openobserve.yaml` - the exact manifest that was running (deployment, service with LB 192.168.50.230, PVC 50Gi on truenas-iscsi, secret refs).
- `openobserve-home-deploy-and-analysis.md` - the original deploy write-up, root password redacted.

Context and the removal record: `openobserve-removal-and-usage-comparison-2026-12-09.md` in the repo root.

The dashboards are OO-native JSON (`dashboardId`, `panels`, `layouts`). To restore them you would need an OO instance and `PUT /api/{org}/dashboards/{id}`; nothing in this repo consumes them automatically.
