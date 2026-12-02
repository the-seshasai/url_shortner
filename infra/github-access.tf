# Lets the GitHub Actions role deploy into the `shortener` namespace only.
# Lives with the cluster, so it is created and destroyed together with it.
data "aws_iam_role" "github" {
  name = "github-actions-ecr-push" # managed in ./ci
}

resource "aws_eks_access_entry" "github" {
  cluster_name  = module.eks.cluster_name
  principal_arn = data.aws_iam_role.github.arn
}

resource "aws_eks_access_policy_association" "github" {
  cluster_name  = module.eks.cluster_name
  principal_arn = aws_eks_access_entry.github.principal_arn
  policy_arn    = "arn:aws:eks::aws:cluster-access-policy/AmazonEKSEditPolicy"

  access_scope {
    type       = "namespace"
    namespaces = ["shortener"]
  }
}
