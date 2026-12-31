# ADR-0014: Dev and prod share one AWS account for now

Status: accepted (2026-12-31)

**Context.** One person runs this project. Dev has run once, for about three hours; prod has never been deployed and holds no user data. The bootstrap already creates separate CI roles and state prefixes for each environment, with one shared state bucket and state key. Each environment's own stack creates its data key. All of this is in one account.

**Options.**
1. One account, separated by names, tags and IAM policies.
2. One account per environment under AWS Organizations. AWS describes the account as an isolation boundary and separates production from non-production this way ([whitepaper](https://docs.aws.amazon.com/whitepapers/latest/organizing-your-aws-environment/benefits-of-using-multiple-aws-accounts.html)).

**Decision.** Option 1, until one of the triggers below is met. Option 2 is the better design for a real production system.

**Why.** Cost is not the reason: Organizations has [no additional charge](https://aws.amazon.com/organizations/faqs/). The reason is work: a second account needs its own bootstrap (state bucket, key, OIDC provider, roles), sign-in setup, budget and account-level security settings, all for environments that run for a few hours and hold no real data.

**What separates the environments today** (`infra/modules/github-oidc`).
- Each deploy role trusts only its own GitHub Environment. Both Environments need approval and accept only `main`; this is set in GitHub, not in Terraform.
- Secrets, images, log buckets and the two workload roles are limited by name; KMS keys by the `Environment` tag; state writes by prefix.
- A Deny blocks many destructive actions on resources tagged for the other environment: delete, modify or reboot databases; delete, update or stop ECS services and tasks; delete or modify load balancers; delete or terminate EC2 resources. It is a list of actions, not a full boundary.

**What it does not separate.** Found by reading the policies, not by testing them on AWS:

| Gap | Effect |
|---|---|
| The Deny lists only some actions. It does not cover changing security group rules or routes (`ec2:AuthorizeSecurityGroupIngress`, `ec2:ReplaceRoute`) or stopping a database (`rds:StopDBInstance`) | The dev deploy role can open a prod security group, break prod routing or stop the prod database, without changing any tag |
| The dev deploy role has `logs:*`, `cloudwatch:*`, `sns:*`, `events:*`, `wafv2:*` and `application-autoscaling:*` on the whole region, and the Deny does not cover them | It can delete prod log groups, alarms, alert topics and event rules, detach the prod WAF, and change prod scaling |
| The Deny depends on the `Environment` tag, but does not stop the role from changing that tag (`ec2:CreateTags`, `rds:AddTagsToResource`) | It can retag a prod resource as dev, and the Deny no longer applies to it |
| The dev plan role has the AWS managed policy `ReadOnlyAccess`, which allows `s3:Get*` on every bucket, and may decrypt with the shared state key | A pull request from a branch in this repository can read the prod state and the prod load balancer logs (client IPs and URLs). The state holds no database password (ADR-0012) |
| Service quotas are shared | A mistake in dev can use up a limit that prod needs |

Separate accounts close all five.

**A gap that separate accounts do not close.** A deploy role may delete and create its two workload roles. The permissions boundary limits what such a role can do, but `iam:CreateRole` has [no condition key](https://docs.aws.amazon.com/service-authorization/latest/reference/list_awsidentityandaccessmanagementiam.html) for the content of the trust policy. A stolen deploy session could therefore create a role that an outside account can assume and that outlives the session. Within the boundary, that role could read this environment's secrets, including the database owner password, pull images and write logs. The approval on the GitHub Environment makes it harder to get a deploy session, and a reviewer can see a trust policy change in the full plan (the ATTENTION list shows only the role's name). Neither one stops a session that is already stolen, because it calls AWS directly.

**Plan guard limit.** The guard checks `rds.force_ssl` on parameter groups that are in the plan. If the database is pointed at another existing group, that group is not checked: the reviewer sees only that the database changes. With one account, the other environment's groups are also available to choose by mistake.

**Move to separate accounts when any of these is true.**
- Prod stores data of real users.
- Prod stays running instead of being destroyed after a test.
- A second person can push to the repository or sign in to the account.

**Before the first prod apply, even in one account.** Close the first four gaps in the table (KNOWN_ISSUES 30).

**Consequences.** Setup stays small and there is one bill. In return, isolation depends on every IAM statement being right, and a new AWS service added to the deploy role is shared by both environments unless someone limits it.
