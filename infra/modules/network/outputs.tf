output "vpc_id" {
  description = "VPC id."
  value       = aws_vpc.this.id
}

output "vpc_cidr" {
  description = "VPC address range."
  value       = aws_vpc.this.cidr_block
}

output "public_subnet_ids" {
  description = "Subnets for the load balancer."
  value       = [for s in aws_subnet.public : s.id]
}

output "private_subnet_ids" {
  description = "Subnets for the application tasks."
  value       = [for s in aws_subnet.private : s.id]
}

output "database_subnet_ids" {
  description = "Subnets for the database."
  value       = [for s in aws_subnet.database : s.id]
}

output "public_subnet_cidrs" {
  description = "Address ranges of the public subnets (where the load balancer nodes live)."
  value       = [for s in aws_subnet.public : s.cidr_block]
}

output "nat_gateway_ids" {
  description = "NAT gateway ids by availability zone. The zone keys are known at plan time, the ids only after apply."
  value       = { for az, n in aws_nat_gateway.this : az => n.id }
}
