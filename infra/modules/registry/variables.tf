variable "name" {
  description = "Repository name."
  type        = string
}

variable "kms_key_arn" {
  description = "Key used to encrypt the images at rest."
  type        = string
}

variable "force_delete" {
  description = "Allow terraform destroy to delete a repository that still holds images (dev only)."
  type        = bool
  default     = false
}

variable "keep_images" {
  description = "How many tagged images to keep."
  type        = number
  default     = 30
}
