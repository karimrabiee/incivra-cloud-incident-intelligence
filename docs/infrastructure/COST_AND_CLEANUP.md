# Cost and cleanup

**Dev ran once, for about three hours on 2026-12-17 (about $0.17 per hour, see `docs/evidence/2026-12-17-first-dev-deploy.md`); prod has never run. Do not leave the stack running for learning: deploy, test, destroy.** The figures below are estimates produced by a reviewer from list prices for eu-central-1 (Fargate $0.0466/vCPU-h and $0.0051/GB-h, NAT $0.052/h + $0.052/GB, ALB $0.027/h + capacity units, public IPv4 $0.005/h, RDS t4g.micro about $0.019/h, t4g.small about $0.038/h). Verify them in the AWS Pricing Calculator before approving a deployment; none of these services is free-tier guaranteed.

| Item (running 24/7) | Dev | Prod |
|---|---|---|
| Fargate (dev 1 API + 1 worker; prod 2 + 2, up to 6 API) | ~$31 | ~$62 |
| NAT gateways and their public IPs | ~$42 | ~$83 |
| NAT data processing | ~$2 | $5-30 |
| Load balancer | ~$29 | ~$33 |
| Database and storage | ~$17 | ~$61 |
| WAF, Container Insights | 0 | ~$18 |
| Logs, flow logs, alarms, KMS, secrets, worker metrics (about 7 custom metrics) | ~$8 | ~$14 |
| **Total per month** | **about $129** | **about $277-302** |

Cheapest way to test: deploy dev, run the checks you need, destroy it. Four hours of dev costs well under $1 for compute and network, plus the ALB and NAT hourly fees.

## Cleanup (dev)
```
cd infra/environments/dev
terraform destroy -var image_tag=destroy
```
Dev is built to be destroyed in one step (images, log bucket and secrets are force-deleted). Afterwards check the console for: NAT gateways, Elastic IPs, load balancers, RDS snapshots (none in dev), CloudWatch log groups, KMS keys (pending deletion for 7 days, then deleted; AWS does not charge for a key in that state unless you cancel the deletion, see [AWS KMS pricing](https://aws.amazon.com/kms/pricing/)).

## Cleanup (prod, deliberately hard)
1. Set `production_safeguards` to false and apply (turns off deletion protection).
2. Empty the ECR repository and the load balancer log bucket.
3. Export any CloudWatch logs you must keep: the destroy deletes the log groups, including the database logs.
4. `terraform destroy -var image_tag=destroy -var certificate_arn=... -var domain_name=...`.
5. A final database snapshot with a timestamp remains (storage cost) and the KMS key waits 30 days.
