# Kubernetes manifests

Layout: `base/` holds the manifests, `overlays/prod/` sets the image and any prod-only patches.
Postgres and Redis run in the cluster as StatefulSets on gp3 EBS volumes.

Preview:  `kubectl kustomize k8s/overlays/prod`
Apply:    `kubectl apply -k k8s/overlays/prod`

## Secrets (real values are never committed)

This repository is public. `k8s/secrets/*.env` is gitignored; only the `*.env.example` templates are in git.

First time: copy each `.env.example` to `.env`, fill it in, then:

    kubectl apply -f k8s/base/namespace.yaml
    kubectl apply -k k8s/secrets

After changing a value, apply again and restart the app:

    kubectl apply -k k8s/secrets
    kubectl -n shortener rollout restart deploy shorten-api redirect

Changing POSTGRES_PASSWORD after Postgres has initialised does not change it in the database.
Keep CODE_KEY unchanged once links exist. Back the `.env` files up in a password manager.
