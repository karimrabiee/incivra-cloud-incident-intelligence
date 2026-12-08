
# Networking Module

Creates the PulseWatch VPC network foundation.

## Resources

- One VPC
- One Internet Gateway
- Two public subnets
- Two private application subnets
- Two isolated database subnets
- Three route tables
- Six route table associations
- One public internet route

## Network Design

| Tier | Purpose | Internet Route |
|---|---|---|
| Public | ALB | Internet Gateway |
| App | ECS API and Worker | None |
| Database | RDS PostgreSQL | None |

## Availability

The module uses two Availability Zones.

## Security

- IPv4 only
- No automatic public IP assignment
- No NAT Gateway
- No direct internet route for application or database subnets
- Security Groups are managed separately

## Limitations

Private application subnets currently have no outbound
internet access or VPC endpoints.

An egress strategy must be implemented before ECS
services are deployed.

## Cost

No NAT Gateway or VPC Endpoint resources are created
by this module.
