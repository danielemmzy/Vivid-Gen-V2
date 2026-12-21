# Scaling path (documented, not provisioned)

Ordered by measured trigger, not by fashion:

1. **Vertical host growth** — when `MemAvailable` sustains below 1.5 GB under the
   production profile or render queue age exceeds the SLO.
2. **Dedicated render host** — when `FFMPEG_MAX_CONCURRENT_RENDERS = 1` cannot keep
   oldest-queued age within target, or FFmpeg starves the API.
3. **Managed PostgreSQL** — when backup/restore RTO cannot be met by the
   documented scripted path, or connection counts saturate.
4. **Separate application host from media host roles** — when CPU or egress on one
   host affects the other.
5. **Kubernetes** — only when ≥3 of: multiple replicated API pods needed,
   independently scaled worker pools, rolling deploys without downtime, per-team
   network policies, GitOps reconciliation. EKS is not provisioned in this campaign.
