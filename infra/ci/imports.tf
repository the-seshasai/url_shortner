# One-time adoption of the hand-made resources. Safe to delete after the first apply.
import {
  to = aws_iam_openid_connect_provider.github
  id = "arn:aws:iam::${data.aws_caller_identity.current.account_id}:oidc-provider/token.actions.githubusercontent.com"
}

import {
  to = aws_ecr_repository.app
  id = "shortner"
}

import {
  to = aws_iam_role.github
  id = "github-actions-ecr-push"
}

import {
  to = aws_iam_role_policy.ecr_push
  id = "github-actions-ecr-push:ecr-policy-github"
}
