#!/usr/bin/env bash
# Tears down the cluster and everything the app created. Leaves infra/ci (role, ECR) alone.
# Safe to run again if it stops part-way.
set -euo pipefail
cd "$(dirname "$0")/.."

REGION=us-east-1
CLUSTER=shortener

confirm() { read -r -p "$1 Type 'yes' to continue: " a; [ "$a" = yes ] || { echo "Stopped."; exit 1; }; }
albs() { aws elbv2 describe-load-balancers --region $REGION \
  --query "LoadBalancers[?starts_with(LoadBalancerName,'k8s-shortene-')].LoadBalancerName" --output text; }
volumes() { aws ec2 describe-volumes --region $REGION \
  --filters Name=tag:kubernetes.io/created-for/pvc/namespace,Values=shortener "$@" \
  --query 'Volumes[].VolumeId' --output text; }

confirm "This DESTROYS the '$CLUSTER' cluster and the app."

clusters=$(aws eks list-clusters --region $REGION --query 'clusters' --output text)
if grep -qw "$CLUSTER" <<<"$clusters"; then
  # use a private kubeconfig so we can never hit another cluster by mistake
  export KUBECONFIG=$(mktemp)
  trap 'rm -f "$KUBECONFIG"' EXIT
  aws eks update-kubeconfig --name $CLUSTER --region $REGION >/dev/null

  echo "== 1. Deleting the Ingress (removes the load balancer)"
  if kubectl get namespace shortener >/dev/null 2>&1; then
    kubectl -n shortener delete ingress --all --timeout=5m
  fi
  for _ in $(seq 30); do [ -z "$(albs)" ] && break; sleep 10; done
  [ -z "$(albs)" ] || { echo "Load balancer still exists: $(albs). Stopping."; exit 1; }

  echo "== 2. Deleting the app namespace"
  kubectl delete namespace shortener --ignore-not-found --timeout=5m
else
  echo "Cluster not found, skipping steps 1 and 2."
fi

echo "== 3. terraform destroy (it will ask you to confirm)"
terraform -chdir=infra destroy

echo "== 4. Leftover data volumes"
left=$(volumes Name=status,Values=available)
if [ -n "$left" ]; then
  echo "$left"
  confirm "PERMANENTLY delete these volumes (your database)?"
  for v in $left; do aws ec2 delete-volume --region $REGION --volume-id "$v"; done
else
  echo "none"
fi

echo "== 5. Log group"
aws logs delete-log-group --region $REGION --log-group-name /aws/eks/$CLUSTER/cluster 2>/dev/null \
  && echo deleted || echo "nothing to delete (or no permission)"

echo "== 6. Check"
echo "clusters:       $(aws eks list-clusters --region $REGION --query clusters --output text)"
echo "load balancers: $(albs)"
echo "app volumes:    $(volumes)"
echo "Done. Empty lines above mean clean."
echo "To stop CI runs failing without a cluster: gh workflow disable build.yml"
