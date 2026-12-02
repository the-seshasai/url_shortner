# Long-lived CI resources. Separate state on purpose: destroying the cluster stack
# in ../ must not delete the pipeline's role or the images.
terraform {
  required_version = ">= 1.10"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }

  # bucket name comes from backend.hcl (gitignored), see infra/backend.hcl.example
  backend "s3" {
    key          = "ci/terraform.tfstate"
    region       = "us-east-1"
    use_lockfile = true
  }
}

provider "aws" {
  region = "us-east-1"
}
