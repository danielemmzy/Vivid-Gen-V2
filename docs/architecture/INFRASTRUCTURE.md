# Vivid-Gen infrastructure architecture (Milestone A, proposed)

```mermaid
flowchart TB
  subgraph Internet
    U[Customer browser]
  end

  subgraph Host[Production host - single VPS, approved later]
    RP[Reverse proxy / TLS]
    FE[Next.js frontend :3000]
    API[FastAPI api]
    W[arq worker]
    RW[render worker - FFmpeg, bounded]
    SCH[scheduler]
    PG[(PostgreSQL - not published)]
    RD[(Redis - not published)]
  end

  subgraph AWS[Media account]
    S3[(S3 private media - PAB, SSE, versioned)]
    CF[CloudFront + OAC]
    IAM[Runtime IAM user - prefix scoped]
    TFSTATE[(Terraform state - encrypted, versioned, locked)]
  end

  SES[SES sender - separate AWS account]

  U -->|HTTPS| RP --> FE
  FE -->|server actions| API
  API --> PG
  API --> RD
  W --> RD
  W --> PG
  RW --> PG
  SCH --> PG
  API -->|signed URLs only| CF --> S3
  API -->|SigV4 prefix-scoped| S3
  API --> SES
  IAM -.-> S3
  Host -.provisioned by.-> TFSTATE
```

## Trust boundaries

| Boundary | Rule |
| --- | --- |
| Customer → edge | HTTPS only; no direct database/Redis/observability port published |
| Frontend → API | internal network; server-side calls carry the session |
| API/worker → providers | contained externally; no live paid calls during acceptance |
| Customer → media | authorised by the application (signed URL + ownership); OAC prevents anonymous origin reads but is **not** customer authorisation |
| Host → AWS | prefix-scoped runtime credentials; no `iam:*` at runtime |
| CI → AWS | OIDC short-lived role (planned); no long-lived keys in GitHub |
| Vivid-Gen ↔ InvoiAI | separate containers, networks, volumes and credentials on the shared host |

## Deliberately not adopted yet

Kubernetes/EKS/ECS, managed databases, a second server, and Ansible-managed host
configuration. Each is deferred until a measured need exists
(see `docs/architecture/SCALING.md`).
