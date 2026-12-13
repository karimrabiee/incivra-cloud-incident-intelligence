# ADR-0008: Run on ECS Fargate, not EKS or EC2

Status: accepted (2026-12-10)

**Context.** INCIVRA is two stateless processes (API, worker) and a PostgreSQL database. One team, no multi-service platform, small budget.

**Options.** (1) ECS on Fargate. (2) EKS. (3) EC2 with Docker. (4) App Runner (cannot run a worker without an HTTP port).

**Decision.** ECS on Fargate behind an ALB, RDS PostgreSQL.

**Why.** No servers to patch; per-task security groups; native rolling deployments with a circuit breaker; autoscaling and logging built in. EKS adds a control-plane fee (about $73 per month) and cluster operations (add-ons, upgrades, IAM mapping) with no benefit for two services. EC2 would put patching and capacity on us.

**Consequences.** Fargate costs more per vCPU than EC2; acceptable at this size. Portability to Kubernetes stays possible because the image and configuration are plain containers and environment variables.
