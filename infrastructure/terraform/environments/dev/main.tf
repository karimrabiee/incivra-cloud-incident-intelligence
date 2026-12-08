
# Root module entry point.
#
# Infrastructure modules will be connected here
# after their interfaces have been designed and reviewed.


module "networking" {
  source = "../../modules/networking"

  name_prefix = local.name_prefix

  vpc_cidr = var.vpc_cidr

  availability_zones = var.availability_zones

  tags = local.common_tags
}
