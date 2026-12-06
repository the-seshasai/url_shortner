# URL Shortener

A self-hosted URL shortener on AWS EKS. Send a long URL, get a short link. Opening the short link redirects to the original URL and counts the click.

## Stack

- App: Python, FastAPI (two services: shorten-api and redirect)
- Data: PostgreSQL (links), Redis (cache and click counts)
- Platform: Kubernetes on AWS EKS, AWS Load Balancer Controller (ALB)
- Infra as code: Terraform
- CI/CD: GitHub Actions with OIDC login to AWS (no stored keys), images in ECR
- Config: Kustomize

## Architecture

### 1. AWS infrastructure

![AWS infrastructure](docs/architecture/AWS_Infra.svg)

- A VPC with two public subnets, one per availability zone. There is no NAT gateway, to keep the cost down.
- An EKS cluster with two `t3.medium` worker nodes, plus an ALB in front of it.
- GitHub Actions logs in to AWS with OIDC (no stored keys) and pushes images to ECR.
- Terraform state lives in an S3 bucket.

### 2. Inside the cluster

![Inside the cluster](docs/architecture/cluster_design.svg)

- The `shortener` namespace runs shorten-api, redirect, Postgres, Redis and the flusher CronJob.
- Postgres and Redis are StatefulSets on EBS volumes.
- The AWS Load Balancer Controller watches the Ingress and creates the ALB.
- The flusher CronJob moves click counts from Redis into Postgres every minute.

### 3. Request flow

![Request flow](docs/architecture/request_flow.svg)

- The ALB sends `/shorten` and `/analytics` to shorten-api, and everything else to redirect.
- shorten-api makes a code and saves the link in Postgres.
- redirect checks Redis first, falls back to Postgres, and returns a 302. Each click is counted in Redis.

### CI/CD

GitHub Actions tests the code, pushes the image to ECR, and deploys to the cluster with Kustomize on every push to `main`.

The editable source for all diagrams is `docs/architecture/shortener.drawio`.

## Run it in your own AWS account

Prerequisites: an AWS account, Terraform 1.10+, AWS CLI, kubectl, and a GitHub fork of this repo.

```bash
git clone https://github.com/<you>/<your-fork>.git && cd <your-fork>

# Terraform state bucket (create it once, before anything else)
aws s3api create-bucket --bucket <STATE_BUCKET> --region us-east-1
aws s3api put-bucket-versioning --bucket <STATE_BUCKET> --versioning-configuration Status=Enabled

cp infra/backend.hcl.example infra/backend.hcl     # put your state bucket name in it

# 1. GitHub access to AWS (OIDC provider, ECR repo, CI role)
terraform -chdir=infra/ci init -backend-config=../backend.hcl
terraform -chdir=infra/ci apply
# then set two GitHub repo variables: AWS_ROLE_ARN and AWS_REGION

# 2. Cluster
terraform -chdir=infra init -backend-config=backend.hcl
terraform -chdir=infra apply
aws eks update-kubeconfig --name shortener --region us-east-1

# 3. App
kubectl apply -k k8s/cluster
cp k8s/secrets/postgres.env.example k8s/secrets/postgres.env     # fill in
cp k8s/secrets/shortener.env.example k8s/secrets/shortener.env   # fill in
kubectl apply -k k8s/secrets
git push origin main                                  # CI builds and deploys

# 4. Public address
kubectl -n shortener get ingress
```

Put that address in `BASE_URL` in `k8s/secrets/shortener.env`, then run `kubectl apply -k k8s/secrets` and `kubectl -n shortener rollout restart deploy shorten-api redirect`. Short links use it.

Notes:

- The CI role only trusts one GitHub repo. A fork must change the `token.actions.githubusercontent.com:sub` line in the `github` role in `infra/ci/github.tf` to its own `repo:<owner>/<repo>:ref:refs/heads/main`.
- The `*.env` files in `k8s/secrets/` are gitignored. Never commit them.
- Tear down with `./scripts/destroy.sh`. The cluster costs money while it runs.

## Usage

```bash
# create a short link
curl -X POST http://<ALB_HOSTNAME>/shorten \
  -H "X-API-Key: <API_KEY>" \
  -H "Content-Type: application/json" \
  -d '{"url": "https://example.com/some/long/path"}'
# {"code":"<code>","short_url":"http://<ALB_HOSTNAME>/<code>"}

# open it (-i shows the 302 and the Location header)
curl -i http://<ALB_HOSTNAME>/<code>

# click count
curl -H "X-API-Key: <API_KEY>" http://<ALB_HOSTNAME>/analytics/<code>
```

`/shorten` also accepts an optional `alias` and `expires_at`.

## Status

HTTP only for now. HTTPS and a custom domain are not set up yet.
