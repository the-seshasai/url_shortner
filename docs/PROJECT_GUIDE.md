# URL Shortener on AWS EKS: project guide

Written 2 December 2026. Part 1 explains the project. Part 2 is the source code and configuration.

## How to use this in a Claude chat
Upload this file and say: "This is my project. Answer my questions using this document. Explain in simple language, one idea at a time. If the document doesn't answer something, say so."

---

# Part 1: Explanation

## 1. What the app does
- `POST /shorten` takes a long URL (optionally a custom alias and an expiry time) and returns a short link. Needs the `X-API-Key` header.
- `GET /{code}` redirects to the long URL and counts the click.
- `GET /analytics/{code}` returns the stored details and click count. Needs the API key.

Stack: Python 3.12, FastAPI, Postgres 16, Redis 7, Docker, Kubernetes (AWS EKS), Terraform, Kustomize, GitHub Actions.

## 2. Architecture

```
Internet -> ALB --/shorten, /analytics--> shorten-api (2 pods) --> Postgres
                 \--everything else----> redirect (2 pods) --> Redis --(miss)--> Postgres
flusher CronJob (every minute): Redis click counters --> Postgres
```

One Docker image runs three workloads; each starts it with a different command.

| Workload | Kubernetes object | Job |
|---|---|---|
| shorten-api | Deployment, 2 pods, port 8001 | Create links, serve analytics |
| redirect | Deployment, 2 pods, port 8002 | Public redirects |
| flusher | CronJob, every minute | Move click counts into Postgres |
| postgres | StatefulSet, 1 pod, 5 Gi gp3 volume | Permanent data |
| redis | StatefulSet, 1 pod, 1 Gi gp3 volume, append-only file | Cache and click counters |

AWS: one VPC (10.0.0.0/16), two public subnets in two availability zones, no NAT gateway, EKS 1.35, two t3.medium nodes. Add-ons: vpc-cni, kube-proxy, coredns, eks-pod-identity-agent, EBS CSI driver. Plus the AWS Load Balancer Controller, ECR, and S3 for Terraform state.

## 3. Request flows and code logic

**Create a link**
1. The API key is compared with `secrets.compare_digest` (constant-time).
2. Input is validated: http or https only, at most 2048 characters; alias 3-50 characters of lowercase letters, digits, `-`, `_`, and not a reserved word; expiry must have a timezone and be in the future.
3. Links pointing back at the service's own hostname (from `BASE_URL`) are rejected.
4. With an alias: insert it, or return 409 if taken.
5. Without: take the next number from a Postgres sequence, encrypt it with FF1 (format-preserving encryption, key `CODE_KEY`) inside the range 62^7, encode in base62, pad to 7 characters. Retry up to 5 times on a collision.

Why this design (my reading of the code): the sequence gives uniqueness, and the encryption stops people guessing neighbouring codes.

**Follow a link**
1. Look for `url:{code}` in Redis.
2. On a miss, read Postgres. Unknown code: 404. Expired: 410.
3. Cache for up to 24 hours, or less if the link expires sooner.
4. Increment `clicks:{code}` in Redis and return a 302.

**Flush clicks:** scan `clicks:*`, read and delete each with `GETDEL`, add the number to `click_count`. So analytics can lag by about a minute.

## 4. Architectural decisions

| Decision | Alternative | Why | Cost of the choice |
|---|---|---|---|
| EKS | A single server or a simpler container service | The goal was to host on EKS | Control plane costs money even when idle |
| Public subnets, no NAT | Private subnets with NAT | Cheaper | Nodes have public IPs |
| Postgres and Redis in the cluster | RDS and ElastiCache | Cheaper | We own backups, upgrades and recovery; each volume lives in one zone |
| StatefulSets with gp3, reclaim policy Retain | Deployments without volumes | Data survives restarts and accidental claim deletion | Leftover volumes need manual deletion |
| ALB through an Ingress | NLB, or NodePort | Path routing needs layer 7; one entry point; TLS can be added | Needs the Load Balancer Controller |
| Controller installed by Helm from Terraform | Raw YAML plus cert-manager | Less work for third-party software | A second tool |
| Kustomize for our own manifests | Helm chart | Plain YAML, no templating | No release history or rollback command |
| Secrets via secretGenerator from gitignored .env files | Hand-typed commands, SOPS, AWS Secrets Manager | Declarative and nothing secret in git | Files live on one machine; back them up |
| Pod Identity for AWS permissions | Keys stored in pods | No long-lived keys | IAM roles to manage |
| GitHub OIDC | Stored AWS keys | Short-lived credentials, limited to this repo's main branch | Trust policy must match the repo exactly |
| Separate Terraform state in infra/ci | One stack | Destroying the cluster keeps the role and images | Two applies |
| CI limited to the shortener namespace | Cluster admin | Least privilege | Namespace and StorageClass applied by hand. CI can still read Secrets in that namespace |
| Immutable image tags = commit SHA | latest tag | Know exactly what is running | Re-runs must skip an existing tag |
| Redirect docs endpoints disabled | Default FastAPI docs | It is the public-facing service | None significant |

## 5. How it is provisioned
1. `infra/ci` (Terraform): GitHub OIDC provider, IAM role, ECR repository. The hand-made originals were imported.
2. `infra` (Terraform): VPC, EKS, nodes, add-ons, Load Balancer Controller, CI access to the cluster.
3. `aws eks update-kubeconfig --name shortener --region us-east-1`
4. `kubectl apply -k k8s/cluster`
5. `kubectl apply -k k8s/secrets`
6. Push to main: tests, build, push to ECR, deploy.
7. Put the ALB address into `BASE_URL`, apply the secrets again, restart the deployments.

Fresh clone: copy `infra/backend.hcl.example` to `backend.hcl`, then `terraform -chdir=infra init -backend-config=backend.hcl` (and `../backend.hcl` for infra/ci).

Teardown: delete the Ingress and wait for the ALB to go; delete the namespace; `terraform -chdir=infra destroy`; delete leftover EBS volumes.

## 6. Problems we hit and what they taught
| Problem | Cause | Fix |
|---|---|---|
| Node group stuck while creating | A two-stage `terraform apply -target` (suggested by Claude Code) left out the internet gateway and routes | Stopped it; added depends_on to the Helm release; one normal apply |
| `Could not resolve host` for the ALB | Load balancer still provisioning | Waited a few minutes |
| Short links showed `http://placeholder` | BASE_URL is only known after the ALB exists | Update the secret and restart |
| State lock error | Two Terraform commands on the same state at once | Let the first one finish |
| Account ID in a public repo | It was written in backend and overlay files | Moved to a gitignored file and placeholders; history still has it |

## 7. Status on 2 December 2026
- Cluster running; app pods Running; CI pipeline passed; end-to-end test passed (create, redirect, analytics counted the click).
- `BASE_URL` in the cluster is still the placeholder.
- The working repository is still public, and older commits contain the AWS account ID. A cleaned copy of the history was rehearsed locally but not published.
- `docs/` (diagrams and this guide) is not committed.
- Rough cost: about 6 US dollars a day (estimate from list prices).

## 8. Known limitations and to-do
- No HTTPS: the API key travels in plain text. Needs a domain and an ACM certificate.
- No Postgres backups.
- Flusher: if the database write fails after `GETDEL`, those clicks are lost.
- Unknown codes are not cached, so repeated bad requests reach Postgres. No rate limiting.
- The redirect service depends on Redis being up.
- The database schema is created at app startup; a migration Job would be cleaner.
- No autoscaling, PodDisruptionBudgets, monitoring or network policies.
- GitHub Actions are pinned by version tag, not commit SHA.
- Separate IAM session planned: who runs Terraform, trust policy, role permissions (the controller policy is broad), state bucket settings, permission boundaries.

## 9. Cost per day (estimate)
EKS control plane 2.40, two nodes 2.00, ALB 0.55-0.75, public IPv4 0.48, disks 0.13, key and logs 0.10-0.50. Total about 6 dollars.

---

# Part 2: Source code and configuration
Left out: lock files, the long official IAM policy JSON, and all real secret values.

## `src/shortener/__init__.py`

````python
def main() -> None:
    print("Hello from shortener!")
````

## `src/shortener/core/cache.py`

````python
import redis

from shortener.core.config import get_settings

client: redis.Redis | None = None


def open_cache() -> None:
    global client
    client = redis.Redis.from_url(get_settings().redis_url, decode_responses=True)
    client.ping()   # fail at startup if Redis is unreachable


def close_cache() -> None:
    global client
    if client is not None:
        client.close()
        client = None
````

## `src/shortener/core/codegen.py`

````python
from ffx import FF1

ALPHABET = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
CODE_LEN = 7
DOMAIN = 62 ** CODE_LEN          # 3,521,614,606,208 possible codes


def encode(n: int) -> str:
    if n == 0:
        return ALPHABET[0]
    out = []
    while n:
        n, r = divmod(n, 62)
        out.append(ALPHABET[r])
    return "".join(reversed(out))


def decode(s: str) -> int:
    n = 0
    for ch in s:
        n = n * 62 + ALPHABET.index(ch)
    return n


def make_cipher(key_hex: str) -> FF1:
    return FF1(bytes.fromhex(key_hex))


def make_code(counter: int, cipher: FF1) -> str:
    scrambled = cipher.encrypt_int(counter, domain=DOMAIN)
    return encode(scrambled).rjust(CODE_LEN, "0")


def counter_from_code(code: str, cipher: FF1) -> int:     # for tests and debugging only
    return cipher.decrypt_int(decode(code), domain=DOMAIN)
````

## `src/shortener/core/config.py`

````python
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str
    redis_url: str = "redis://localhost:6379/0"
    base_url: str = "http://localhost:8001"
    code_key: str
    api_key: str


@lru_cache
def get_settings() -> Settings:
    return Settings()
````

## `src/shortener/core/db.py`

````python
from psycopg_pool import ConnectionPool

from shortener.core.config import get_settings

SCHEMA = """
CREATE SEQUENCE IF NOT EXISTS url_id_seq START 1;

CREATE TABLE IF NOT EXISTS url_mappings (
    short_code  TEXT PRIMARY KEY,
    long_url    TEXT NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at  TIMESTAMPTZ,
    click_count BIGINT NOT NULL DEFAULT 0,
    is_custom   BOOLEAN NOT NULL DEFAULT FALSE
);
"""

pool: ConnectionPool | None = None


def open_pool() -> None:
    global pool
    pool = ConnectionPool(get_settings().database_url, min_size=1, max_size=10, open=True)
    pool.wait()
    with pool.connection() as conn:
        conn.execute(SCHEMA)


def close_pool() -> None:
    global pool
    if pool is not None:
        pool.close()
        pool = None
````

## `src/shortener/core/repo.py`

````python
from datetime import datetime

from psycopg.rows import dict_row

from shortener.core import db


def next_id() -> int:
    with db.pool.connection() as conn:
        return conn.execute("SELECT nextval('url_id_seq')").fetchone()[0]


def insert_mapping(
    code: str, long_url: str, expires_at: datetime | None, is_custom: bool
) -> bool:
    """Insert a row. Returns False if the code already exists."""
    with db.pool.connection() as conn:
        row = conn.execute(
            """
            INSERT INTO url_mappings (short_code, long_url, expires_at, is_custom)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (short_code) DO NOTHING
            RETURNING short_code
            """,
            (code, long_url, expires_at, is_custom),
        ).fetchone()
        return row is not None


def get_stats(code: str) -> dict | None:
    with db.pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            """
            SELECT short_code, long_url, created_at, expires_at, click_count, is_custom
            FROM url_mappings WHERE short_code = %s
            """,
            (code,),
        )
        return cur.fetchone()
    
def get_target(code: str) -> dict | None:
    with db.pool.connection() as conn, conn.cursor(row_factory=dict_row) as cur:
        cur.execute(
            "SELECT long_url, expires_at FROM url_mappings WHERE short_code = %s",
            (code,),
        )
        return cur.fetchone()

def add_clicks(code: str, n: int) -> None:
    with db.pool.connection() as conn:
        conn.execute(
            "UPDATE url_mappings SET click_count = click_count + %s WHERE short_code = %s",
            (n, code),
        )
````

## `src/shortener/core/resolver.py`

````python
from datetime import UTC, datetime

from shortener.core import cache, repo

CACHE_TTL = 24 * 3600   # seconds


class NotFound(Exception):
    pass


class Expired(Exception):
    pass


def resolve(code: str) -> str:
    """Return the long URL for a code, and count the click."""
    key = f"url:{code}"
    url = cache.client.get(key)

    if url is None:                                   # cache miss → ask Postgres
        row = repo.get_target(code)
        if row is None:
            raise NotFound(code)

        now = datetime.now(UTC)
        expires_at = row["expires_at"]
        if expires_at is not None and expires_at <= now:
            raise Expired(code)

        url = row["long_url"]
        ttl = CACHE_TTL
        if expires_at is not None:
            ttl = min(ttl, int((expires_at - now).total_seconds()))
        if ttl > 0:
            cache.client.set(key, url, ex=ttl)

    cache.client.incr(f"clicks:{code}")               # buffered click count
    return url
````

## `src/shortener/core/routes_shorten.py`

````python
from functools import lru_cache
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException

from shortener.core import service, repo
from shortener.core.codegen import make_cipher
from shortener.core.config import get_settings
from shortener.core.schema import ShortenRequest, ShortenResponse
from shortener.core.security import require_api_key

router = APIRouter()


@lru_cache
def get_cipher():
    return make_cipher(get_settings().code_key)


@router.post(
    "/shorten",
    status_code=201,
    response_model=ShortenResponse,
    dependencies=[Depends(require_api_key)],
)
def shorten(body: ShortenRequest) -> ShortenResponse:
    settings = get_settings()

    own_host = urlparse(settings.base_url).hostname
    if urlparse(body.url).hostname == own_host:
        raise HTTPException(status_code=422, detail="cannot shorten a link to this service")

    try:
        code = service.create_short_url(body.url, get_cipher(), body.alias, body.expires_at)
    except service.AliasTaken:
        raise HTTPException(status_code=409, detail="alias already taken")
    except service.CodeGenerationFailed:
        raise HTTPException(status_code=503, detail="could not generate a code, try again")

    return ShortenResponse(code=code, short_url=f"{settings.base_url.rstrip('/')}/{code}")

@router.get("/analytics/{code}", dependencies=[Depends(require_api_key)])
def analytics(code: str) -> dict:
    row = repo.get_stats(code)
    if row is None:
        raise HTTPException(status_code=404, detail="code not found")
    return row
````

## `src/shortener/core/schema.py`

````python
import re
from datetime import datetime, timezone
from urllib.parse import urlparse

from pydantic import BaseModel, field_validator

ALIAS_RE = re.compile(r"^[a-z0-9_-]{3,50}$")
RESERVED = {"shorten", "analytics", "healthz", "docs", "openapi.json", "api", "admin"}


class ShortenRequest(BaseModel):
    url: str
    alias: str | None = None
    expires_at: datetime | None = None

    @field_validator("url")
    @classmethod
    def check_url(cls, v: str) -> str:
        if len(v) > 2048:
            raise ValueError("url too long (max 2048 characters)")
        parsed = urlparse(v)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError("url must start with http:// or https://")
        return v

    @field_validator("alias")
    @classmethod
    def check_alias(cls, v: str | None) -> str | None:
        if v is None:
            return v
        if not ALIAS_RE.fullmatch(v):
            raise ValueError("alias must be 3-50 chars: lowercase letters, digits, - or _")
        if v in RESERVED:
            raise ValueError("alias is reserved")
        return v

    @field_validator("expires_at")
    @classmethod
    def check_expiry(cls, v: datetime | None) -> datetime | None:
        if v is None:
            return v
        if v.tzinfo is None:
            raise ValueError("expires_at must include a timezone, e.g. 2027-01-01T00:00:00Z")
        if v <= datetime.now(timezone.utc):
            raise ValueError("expires_at must be in the future")
        return v


class ShortenResponse(BaseModel):
    code: str
    short_url: str
````

## `src/shortener/core/security.py`

````python
import secrets

from fastapi import Header, HTTPException

from shortener.core.config import get_settings


def require_api_key(x_api_key: str = Header(default="")) -> None:
    expected = get_settings().api_key
    if not secrets.compare_digest(x_api_key.encode(), expected.encode()):
        raise HTTPException(status_code=401, detail="invalid or missing API key")
````

## `src/shortener/core/service.py`

````python
from datetime import datetime

from ffx import FF1

from shortener.core import repo
from shortener.core.codegen import make_code

MAX_ATTEMPTS = 5


class AliasTaken(Exception):
    """The requested custom alias already exists."""


class CodeGenerationFailed(Exception):
    """Could not find a free generated code after MAX_ATTEMPTS tries."""


def create_short_url(
    long_url: str,
    cipher: FF1,
    alias: str | None = None,
    expires_at: datetime | None = None,
) -> str:
    """Store the mapping and return the short code."""
    if alias is not None:
        if not repo.insert_mapping(alias, long_url, expires_at, is_custom=True):
            raise AliasTaken(alias)
        return alias

    for _ in range(MAX_ATTEMPTS):
        code = make_code(repo.next_id(), cipher)
        if repo.insert_mapping(code, long_url, expires_at, is_custom=False):
            return code

    raise CodeGenerationFailed()
````

## `src/shortener/flusher.py`

````python
from shortener.core import cache, db, repo


def flush() -> int:
    total = 0
    for key in cache.client.scan_iter(match="clicks:*", count=100):
        n = cache.client.getdel(key)      # read + delete atomically
        if n is None:                     # another run got it first
            continue
        repo.add_clicks(key.removeprefix("clicks:"), int(n))
        total += int(n)
    return total


def main() -> None:
    db.open_pool()
    cache.open_cache()
    try:
        print(f"flushed {flush()} clicks")
    finally:
        cache.close_cache()
        db.close_pool()


if __name__ == "__main__":
    main()
````

## `src/shortener/redirect_app.py`

````python
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.responses import RedirectResponse

from shortener.core import cache, db, resolver


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.open_pool()
    cache.open_cache()
    yield
    cache.close_cache()
    db.close_pool()


# no /docs or /openapi.json on the public-facing service
app = FastAPI(title="shortener: redirect service", lifespan=lifespan,
              docs_url=None, redoc_url=None, openapi_url=None)


@app.get("/healthz")          # must come before /{code}, or "healthz" would be treated as a code
def healthz() -> dict:
    return {"status": "ok"}


@app.get("/{code}")
def redirect(code: str):
    try:
        url = resolver.resolve(code)
    except resolver.NotFound:
        raise HTTPException(status_code=404, detail="not found")
    except resolver.Expired:
        raise HTTPException(status_code=410, detail="link expired")
    return RedirectResponse(url, status_code=302)
````

## `src/shortener/shorten_app.py`

````python
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Depends
from shortener.core.security import require_api_key
from shortener.core import db
from shortener.core.routes_shorten import router
from shortener.core import repo, service

@asynccontextmanager
async def lifespan(app: FastAPI):
    db.open_pool()      # runs once at startup
    yield               # the app serves requests here
    db.close_pool()     # runs once at shutdown


app = FastAPI(title="shortener: shorten service", lifespan=lifespan)
app.include_router(router)


@app.get("/healthz")
def healthz() -> dict:
    return {"status": "ok"}
````

## `tests/test_codegen.py`

````python
import pytest
from shortener.core.codegen import (
    ALPHABET, CODE_LEN, DOMAIN, counter_from_code, decode, encode, make_cipher, make_code,
)

KEY = "2b7e151628aed2a6abf7158809cf4f3c"
cipher = make_cipher(KEY)


def test_encode_and_decode_known_values():
    assert encode(0) == "0"
    assert encode(61) == "Z"
    assert encode(62) == "10"
    assert decode("10") == 62


def test_roundtrip_counter_to_code_and_back():
    for n in [0, 1, 2, 12345, 10**9, DOMAIN - 1]:
        assert counter_from_code(make_code(n, cipher), cipher) == n


def test_code_is_7_chars_from_alphabet():
    for n in range(1, 200):
        code = make_code(n, cipher)
        assert len(code) == CODE_LEN and set(code) <= set(ALPHABET)


def test_no_collisions_over_5000():
    assert len({make_code(n, cipher) for n in range(1, 5001)}) == 5000


def test_different_key_gives_different_code():
    other = make_cipher("00112233445566778899aabbccddeeff")
    assert make_code(1, cipher) != make_code(1, other)


def test_out_of_range_counter_is_rejected():
    with pytest.raises(ValueError):
        make_code(DOMAIN, cipher)
````

## `tests/test_repo.py`

````python
import pytest

from shortener.core import db, repo


@pytest.fixture(scope="module", autouse=True)
def pool():
    db.open_pool()
    yield
    with db.pool.connection() as conn:
        conn.execute("DELETE FROM url_mappings WHERE short_code LIKE 'zz-test-%'")
    db.close_pool()


def test_next_id_increases():
    assert repo.next_id() < repo.next_id()


def test_insert_then_duplicate_rejected():
    assert repo.insert_mapping("zz-test-dup", "https://example.com", None, True) is True
    assert repo.insert_mapping("zz-test-dup", "https://example.com/2", None, True) is False


def test_get_stats_returns_row():
    repo.insert_mapping("zz-test-stats", "https://example.com/x", None, True)
    row = repo.get_stats("zz-test-stats")
    assert row["long_url"] == "https://example.com/x"
    assert row["click_count"] == 0


def test_missing_code_returns_none():
    assert repo.get_stats("zz-test-nope") is None
````

## `tests/test_service.py`

````python
import pytest

from shortener.core import db, repo, service
from shortener.core.codegen import make_cipher

CIPHER = make_cipher("2b7e151628aed2a6abf7158809cf4f3c")


@pytest.fixture(scope="module", autouse=True)
def pool():
    db.open_pool()
    yield
    db.close_pool()


def test_generated_code_is_7_chars_and_stored():
    code = service.create_short_url("https://example.com/a", CIPHER)
    assert len(code) == 7
    assert repo.get_stats(code) is not None


def test_two_submissions_get_different_codes():
    a = service.create_short_url("https://example.com/same", CIPHER)
    b = service.create_short_url("https://example.com/same", CIPHER)
    assert a != b


def test_custom_alias_works_then_conflicts():
    alias = "zz-test-service-alias"
    assert service.create_short_url("https://example.com/b", CIPHER, alias=alias) == alias
    with pytest.raises(service.AliasTaken):
        service.create_short_url("https://example.com/c", CIPHER, alias=alias)
````

## `infra/backend.hcl.example`

````
# copy to backend.hcl, then:
#   terraform -chdir=infra init -backend-config=backend.hcl
#   terraform -chdir=infra/ci init -backend-config=../backend.hcl
bucket = "shortener-tfstate-<ACCOUNT_ID>"
````

## `infra/ci/github.tf`

````hcl
data "aws_caller_identity" "current" {}

resource "aws_iam_openid_connect_provider" "github" {
  url             = "https://token.actions.githubusercontent.com"
  client_id_list  = ["sts.amazonaws.com"]
  thumbprint_list = ["ab9d0263244dd0326eb67015705a667e79cfe998"]

  lifecycle { prevent_destroy = true }
}

resource "aws_ecr_repository" "app" {
  name                 = "shortner" # existing name, kept: renaming would recreate the repo
  image_tag_mutability = "IMMUTABLE"

  image_scanning_configuration {
    scan_on_push = false
  }

  lifecycle { prevent_destroy = true }
}

resource "aws_iam_role" "github" {
  name = "github-actions-ecr-push"

  # only this repository's main branch can assume the role
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Federated = aws_iam_openid_connect_provider.github.arn }
      Action    = "sts:AssumeRoleWithWebIdentity"
      Condition = {
        StringEquals = { "token.actions.githubusercontent.com:aud" = "sts.amazonaws.com" }
        StringLike   = { "token.actions.githubusercontent.com:sub" = "repo:the-seshasai@94881198/url_shortner@1467139607:ref:refs/heads/main" }
      }
    }]
  })

  lifecycle { prevent_destroy = true }
}

resource "aws_iam_role_policy" "ecr_push" {
  name = "ecr-policy-github"
  role = aws_iam_role.github.name

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = "ecr:GetAuthorizationToken"
        Resource = "*"
      },
      {
        Effect = "Allow"
        Action = [
          "ecr:BatchCheckLayerAvailability",
          "ecr:BatchGetImage",
          "ecr:InitiateLayerUpload",
          "ecr:UploadLayerPart",
          "ecr:CompleteLayerUpload",
          "ecr:PutImage",
        ]
        Resource = aws_ecr_repository.app.arn
      },
    ]
  })
}

# new: lets CI run `aws eks update-kubeconfig`
resource "aws_iam_role_policy" "eks_describe" {
  name = "eks-describe-cluster"
  role = aws_iam_role.github.name

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = "eks:DescribeCluster"
      Resource = "arn:aws:eks:us-east-1:${data.aws_caller_identity.current.account_id}:cluster/shortener"
    }]
  })
}
````

## `infra/ci/imports.tf`

````hcl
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
````

## `infra/ci/main.tf`

````hcl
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
````

## `infra/ebs-role.tf`

````hcl
resource "aws_iam_role" "ebs_csi" {
  name = "${local.name}-ebs-csi"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "pods.eks.amazonaws.com" }
      Action    = ["sts:AssumeRole", "sts:TagSession"]
    }]
  })
}

resource "aws_iam_role_policy_attachment" "ebs_csi" {
  role       = aws_iam_role.ebs_csi.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonEBSCSIDriverPolicy"
}
````

## `infra/eks.tf`

````hcl
module "eks" {
  source  = "terraform-aws-modules/eks/aws"
  version = "~> 21.0"

  name               = local.name
  kubernetes_version = "1.35"

  vpc_id     = module.vpc.vpc_id
  subnet_ids = module.vpc.public_subnets

  endpoint_public_access                   = true
  enable_cluster_creator_admin_permissions = true

  addons = {
    coredns                = {}
    kube-proxy             = {}
    vpc-cni                = { before_compute = true }
    eks-pod-identity-agent = { before_compute = true }
    aws-ebs-csi-driver = {
      resolve_conflicts_on_create = "OVERWRITE"
      pod_identity_association = [{
        role_arn        = aws_iam_role.ebs_csi.arn
        service_account = "ebs-csi-controller-sa"
      }]
    }
  }

  eks_managed_node_groups = {
    default = {
      ami_type       = "AL2023_x86_64_STANDARD"
      instance_types = ["t3.medium"]
      min_size       = 2
      max_size       = 2
      desired_size   = 2
    }
  }
}
````

## `infra/github-access.tf`

````hcl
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
````

## `infra/lbc.tf`

````hcl
# AWS Load Balancer Controller: watches Ingress objects and creates the ALB.

resource "aws_iam_policy" "lbc" {
  name   = "${local.name}-aws-load-balancer-controller"
  policy = file("${path.module}/lbc-iam-policy.json") # official policy, pinned to controller v3.7.0
}

resource "aws_iam_role" "lbc" {
  name = "${local.name}-lbc"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "pods.eks.amazonaws.com" }
      Action    = ["sts:AssumeRole", "sts:TagSession"]
    }]
  })
}

resource "aws_iam_role_policy_attachment" "lbc" {
  role       = aws_iam_role.lbc.name
  policy_arn = aws_iam_policy.lbc.arn
}

# Pod Identity: the controller's service account gets the role above
resource "aws_eks_pod_identity_association" "lbc" {
  cluster_name    = module.eks.cluster_name
  namespace       = "kube-system"
  service_account = "aws-load-balancer-controller"
  role_arn        = aws_iam_role.lbc.arn
}

resource "helm_release" "lbc" {
  name       = "aws-load-balancer-controller"
  namespace  = "kube-system"
  repository = "https://aws.github.io/eks-charts"
  chart      = "aws-load-balancer-controller"
  version    = "3.7.0"

  set {
    name  = "clusterName"
    value = module.eks.cluster_name
  }
  set {
    name  = "region"
    value = "us-east-1"
  }
  set {
    name  = "vpcId"
    value = module.vpc.vpc_id
  }
  set {
    name  = "serviceAccount.name"
    value = "aws-load-balancer-controller"
  }

  # wait for the whole cluster (nodes, add-ons) and network before installing
  depends_on = [module.vpc, module.eks, aws_eks_pod_identity_association.lbc]
}
````

## `infra/main.tf`

````hcl
terraform {
  required_version = ">= 1.10"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
    helm = {
      source  = "hashicorp/helm"
      version = "~> 2.17"
    }
  }

  # bucket name comes from backend.hcl (gitignored), see infra/backend.hcl.example
  backend "s3" {
    key          = "eks/terraform.tfstate"
    region       = "us-east-1"
    use_lockfile = true
  }
}

provider "aws" {
  region = "us-east-1"
}

# Helm talks to the cluster using a short-lived token from the AWS CLI
provider "helm" {
  kubernetes {
    host                   = module.eks.cluster_endpoint
    cluster_ca_certificate = base64decode(module.eks.cluster_certificate_authority_data)
    exec {
      api_version = "client.authentication.k8s.io/v1beta1"
      command     = "aws"
      args        = ["eks", "get-token", "--cluster-name", module.eks.cluster_name]
    }
  }
}
````

## `infra/output.tf`

````hcl
output "cluster_name" {
  value = module.eks.cluster_name
}
````

## `infra/vpc.tf`

````hcl
data "aws_availability_zones" "available" {
  state = "available"
}

locals {
  name = "shortener"
  azs  = slice(data.aws_availability_zones.available.names, 0, 2)
}

module "vpc" {
  source  = "terraform-aws-modules/vpc/aws"
  version = "~> 6.0"

  name = local.name
  cidr = "10.0.0.0/16"
  azs  = local.azs

  public_subnets          = ["10.0.1.0/24", "10.0.2.0/24"]
  map_public_ip_on_launch = true
  enable_nat_gateway      = false
  enable_dns_hostnames    = true

  # lets the load balancer controller find these subnets later
  public_subnet_tags = {
    "kubernetes.io/role/elb"              = "1"
    "kubernetes.io/cluster/${local.name}" = "shared"
  }
}
````

## `k8s/README.md`

````markdown
# Kubernetes manifests

Layout: `base/` holds the manifests, `overlays/prod/` sets the image and any prod-only patches.
Postgres and Redis run in the cluster as StatefulSets on gp3 EBS volumes.

Preview:  `kubectl kustomize k8s/overlays/prod`
First on a new cluster: `kubectl apply -k k8s/cluster`, then the Secrets (below).
Apply:    `kubectl apply -k k8s/overlays/prod` (CI does this on every push to main)

## Secrets (real values are never committed)

This repository is public. `k8s/secrets/*.env` is gitignored; only the `*.env.example` templates are in git.

First time: copy each `.env.example` to `.env`, fill it in, then:

    kubectl apply -k k8s/cluster
    kubectl apply -k k8s/secrets

After changing a value, apply again and restart the app:

    kubectl apply -k k8s/secrets
    kubectl -n shortener rollout restart deploy shorten-api redirect

Changing POSTGRES_PASSWORD after Postgres has initialised does not change it in the database.
Keep CODE_KEY unchanged once links exist. Back the `.env` files up in a password manager.
````

## `k8s/base/flusher.yaml`

````yaml
apiVersion: batch/v1
kind: CronJob
metadata:
  name: flusher
spec:
  schedule: "* * * * *"          # every minute: moves click counts from Redis to Postgres
  concurrencyPolicy: Forbid      # never overlap two runs
  successfulJobsHistoryLimit: 1
  failedJobsHistoryLimit: 3
  jobTemplate:
    spec:
      backoffLimit: 1
      template:
        spec:
          restartPolicy: Never
          containers:
            - name: flusher
              image: shortener
              command: ["python", "-m", "shortener.flusher"]
              envFrom:
                - secretRef: { name: shortener-env }
              resources:
                requests: { cpu: 50m, memory: 64Mi }
                limits: { memory: 128Mi }
````

## `k8s/base/ingress.yaml`

````yaml
apiVersion: networking.k8s.io/v1
kind: Ingress
metadata:
  name: shortener
  annotations:
    alb.ingress.kubernetes.io/scheme: internet-facing
    alb.ingress.kubernetes.io/target-type: ip
    alb.ingress.kubernetes.io/healthcheck-path: /healthz
    alb.ingress.kubernetes.io/listen-ports: '[{"HTTP": 80}]'
spec:
  ingressClassName: alb
  rules:
    - http:
        paths:
          # API endpoints (need X-API-Key)
          - path: /shorten
            pathType: Exact
            backend: { service: { name: shorten-api, port: { number: 80 } } }
          - path: /analytics
            pathType: Prefix
            backend: { service: { name: shorten-api, port: { number: 80 } } }
          # everything else is a short code
          - path: /
            pathType: Prefix
            backend: { service: { name: redirect, port: { number: 80 } } }
````

## `k8s/base/kustomization.yaml`

````yaml
apiVersion: kustomize.config.k8s.io/v1beta1
kind: Kustomization
namespace: shortener
resources:
  - postgres.yaml
  - redis.yaml
  - shorten-api.yaml
  - redirect.yaml
  - flusher.yaml
  - ingress.yaml
# The Secrets `shortener-env` and `postgres-env` are NOT in git; they are built by k8s/secrets (see k8s/README.md).
````

## `k8s/base/postgres.yaml`

````yaml
apiVersion: apps/v1
kind: StatefulSet
metadata:
  name: postgres
spec:
  serviceName: postgres
  replicas: 1
  selector:
    matchLabels: { app: postgres }
  template:
    metadata:
      labels: { app: postgres }
    spec:
      containers:
        - name: postgres
          image: postgres:16
          ports:
            - containerPort: 5432
          envFrom:
            - secretRef: { name: postgres-env }   # POSTGRES_USER / POSTGRES_PASSWORD / POSTGRES_DB
          env:
            - name: PGDATA   # subdirectory, because the EBS mount root contains lost+found
              value: /var/lib/postgresql/data/pgdata
          volumeMounts:
            - name: data
              mountPath: /var/lib/postgresql/data
          readinessProbe:
            exec: { command: ["sh", "-c", "pg_isready -U \"$POSTGRES_USER\" -d \"$POSTGRES_DB\""] }
            periodSeconds: 5
          livenessProbe:
            exec: { command: ["sh", "-c", "pg_isready -U \"$POSTGRES_USER\" -d \"$POSTGRES_DB\""] }
            initialDelaySeconds: 30
            periodSeconds: 10
          resources:
            requests: { cpu: 200m, memory: 256Mi }
            limits: { memory: 512Mi }
  volumeClaimTemplates:
    - metadata:
        name: data
      spec:
        accessModes: ["ReadWriteOnce"]
        storageClassName: gp3
        resources:
          requests: { storage: 5Gi }
---
apiVersion: v1
kind: Service
metadata:
  name: postgres
spec:
  clusterIP: None        # headless: stable DNS name `postgres`
  selector: { app: postgres }
  ports:
    - port: 5432
````

## `k8s/base/redirect.yaml`

````yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: redirect
spec:
  replicas: 2
  selector:
    matchLabels: { app: redirect }
  template:
    metadata:
      labels: { app: redirect }
    spec:
      containers:
        - name: app
          image: shortener
          command: ["uvicorn", "shortener.redirect_app:app", "--host", "0.0.0.0", "--port", "8002"]
          ports:
            - containerPort: 8002
          envFrom:
            - secretRef: { name: shortener-env }
          readinessProbe:
            httpGet: { path: /healthz, port: 8002 }
            periodSeconds: 5
          livenessProbe:
            httpGet: { path: /healthz, port: 8002 }
            initialDelaySeconds: 10
            periodSeconds: 10
          resources:
            requests: { cpu: 100m, memory: 128Mi }
            limits: { memory: 256Mi }
---
apiVersion: v1
kind: Service
metadata:
  name: redirect
spec:
  selector: { app: redirect }
  ports:
    - port: 80
      targetPort: 8002
````

## `k8s/base/redis.yaml`

````yaml
apiVersion: apps/v1
kind: StatefulSet
metadata:
  name: redis
spec:
  serviceName: redis
  replicas: 1
  selector:
    matchLabels: { app: redis }
  template:
    metadata:
      labels: { app: redis }
    spec:
      containers:
        - name: redis
          image: redis:7
          args: ["--appendonly", "yes", "--dir", "/data"]   # persist click counts across restarts
          ports:
            - containerPort: 6379
          volumeMounts:
            - name: data
              mountPath: /data
          readinessProbe:
            exec: { command: ["redis-cli", "ping"] }
            periodSeconds: 5
          livenessProbe:
            exec: { command: ["redis-cli", "ping"] }
            initialDelaySeconds: 10
            periodSeconds: 10
          resources:
            requests: { cpu: 50m, memory: 64Mi }
            limits: { memory: 256Mi }
  volumeClaimTemplates:
    - metadata:
        name: data
      spec:
        accessModes: ["ReadWriteOnce"]
        storageClassName: gp3
        resources:
          requests: { storage: 1Gi }
---
apiVersion: v1
kind: Service
metadata:
  name: redis
spec:
  clusterIP: None
  selector: { app: redis }
  ports:
    - port: 6379
````

## `k8s/base/shorten-api.yaml`

````yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: shorten-api
spec:
  replicas: 2
  selector:
    matchLabels: { app: shorten-api }
  template:
    metadata:
      labels: { app: shorten-api }
    spec:
      containers:
        - name: app
          image: shortener   # replaced by the overlay's `images:` entry
          # default CMD in the Dockerfile is the shorten service on :8001
          ports:
            - containerPort: 8001
          envFrom:
            - secretRef: { name: shortener-env }
          readinessProbe:
            httpGet: { path: /healthz, port: 8001 }
            periodSeconds: 5
          livenessProbe:
            httpGet: { path: /healthz, port: 8001 }
            initialDelaySeconds: 10
            periodSeconds: 10
          resources:
            requests: { cpu: 100m, memory: 128Mi }
            limits: { memory: 256Mi }
---
apiVersion: v1
kind: Service
metadata:
  name: shorten-api
spec:
  selector: { app: shorten-api }
  ports:
    - port: 80
      targetPort: 8001
````

## `k8s/cluster/kustomization.yaml`

````yaml
# Cluster-wide objects. Apply by hand once per cluster (CI has no permission for these):
#   kubectl apply -k k8s/cluster
apiVersion: kustomize.config.k8s.io/v1beta1
kind: Kustomization
resources:
  - namespace.yaml
  - storageclass.yaml
````

## `k8s/cluster/namespace.yaml`

````yaml
apiVersion: v1
kind: Namespace
metadata:
  name: shortener
````

## `k8s/cluster/storageclass.yaml`

````yaml
apiVersion: storage.k8s.io/v1
kind: StorageClass
metadata:
  name: gp3
provisioner: ebs.csi.aws.com
parameters:
  type: gp3
volumeBindingMode: WaitForFirstConsumer   # create the volume in the AZ where the pod lands
reclaimPolicy: Retain                     # deleting the PVC does not delete the data volume
allowVolumeExpansion: true
````

## `k8s/overlays/prod/kustomization.yaml`

````yaml
apiVersion: kustomize.config.k8s.io/v1beta1
kind: Kustomization
resources:
  - ../../base
images:
  - name: shortener
    newName: ACCOUNT_ID.dkr.ecr.us-east-1.amazonaws.com/shortner
    newTag: 067af76afea2ddfe36a00e3da2e5511fc7967694   # placeholder registry above: CI sets the real image. CI will set this to the git SHA: kustomize edit set image shortener=...:<sha>
````

## `k8s/secrets/kustomization.yaml`

````yaml
# Builds the two Secrets from local, gitignored files. Apply by hand:
#   kubectl apply -k k8s/secrets
# Kept separate from the app so CI can deploy without ever holding these values.
apiVersion: kustomize.config.k8s.io/v1beta1
kind: Kustomization
namespace: shortener
generatorOptions:
  disableNameSuffixHash: true   # the workloads refer to these exact names
secretGenerator:
  - name: postgres-env
    envs: [postgres.env]
  - name: shortener-env
    envs: [shortener.env]
````

## `k8s/secrets/postgres.env.example`

````
# copy to postgres.env and fill in. Never put real values in this file.
POSTGRES_USER=shortener
POSTGRES_PASSWORD=<openssl rand -hex 16>
POSTGRES_DB=shortener
````

## `k8s/secrets/shortener.env.example`

````
# copy to shortener.env and fill in. Never put real values in this file.
DATABASE_URL=postgresql://shortener:<same password as postgres.env>@postgres:5432/shortener
REDIS_URL=redis://redis:6379/0
BASE_URL=http://<ALB hostname>
CODE_KEY=<openssl rand -hex 16>
API_KEY=<openssl rand -hex 32>
````

## `.devcontainer/devcontainer.json`

````json
{
  "name": "shortener",
  "dockerComposeFile": "docker-compose.yml",
  "service": "app",
  "workspaceFolder": "/workspaces/${localWorkspaceFolderBasename}",
  "forwardPorts": [8001, 8002],
  "postCreateCommand": "pip install uv && uv sync",
  "features": {
    "ghcr.io/devcontainers/features/docker-in-docker:2": { "moby": false }
  },
  "customizations": {
    "vscode": {
      "extensions": ["ms-python.python", "charliermarsh.ruff"]
    }
  }
}
````

## `.devcontainer/docker-compose.yml`

````yaml
services:
  app:
    image: mcr.microsoft.com/devcontainers/python:3.12
    volumes:
      - ../..:/workspaces:cached
    command: sleep infinity
    environment:
      DATABASE_URL: postgresql://shortener:shortener@postgres:5432/shortener
      REDIS_URL: redis://redis:6379/0
      BASE_URL: http://localhost:8001
      CODE_KEY: "00112233445566778899aabbccddeeff"
      API_KEY: "dev-only-api-key"
    depends_on:
      - postgres
      - redis

  postgres:
    image: postgres:16
    restart: unless-stopped
    environment:
      POSTGRES_USER: shortener
      POSTGRES_PASSWORD: shortener
      POSTGRES_DB: shortener
    volumes:
      - pgdata:/var/lib/postgresql/data

  redis:
    image: redis:7
    restart: unless-stopped

volumes:
  pgdata:
````

## `.dockerignore`

````
.git
.venv
__pycache__/
*.py[cod]
.pytest_cache/
.ruff_cache/
.env
.env.*
!.env.example
.devcontainer
.vscode
.idea
tests

# never send secret values into the image build
k8s/secrets/*.env
````

## `.github/workflows/build.yml`

````yaml
name: build-and-deploy

on:
  push:
    branches: [main]

permissions:
  id-token: write   # lets the job request the OIDC token
  contents: read

concurrency:
  group: deploy-main   # never run two deploys at once

jobs:
  test:
    runs-on: ubuntu-latest
    services:
      postgres:
        image: postgres:16
        env:
          POSTGRES_USER: shortener
          POSTGRES_PASSWORD: shortener
          POSTGRES_DB: shortener
        ports: ["5432:5432"]
        options: >-
          --health-cmd "pg_isready -U shortener"
          --health-interval 5s --health-retries 10
      redis:
        image: redis:7
        ports: ["6379:6379"]
    env:   # throwaway values for the test containers only
      DATABASE_URL: postgresql://shortener:shortener@localhost:5432/shortener
      REDIS_URL: redis://localhost:6379/0
      CODE_KEY: "00112233445566778899aabbccddeeff"
      API_KEY: test-only-api-key
    steps:
      - uses: actions/checkout@v4
      - uses: astral-sh/setup-uv@v6
      - run: uv sync --frozen
      - run: uv run pytest

  deploy:
    needs: test
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4

      - uses: aws-actions/configure-aws-credentials@v4
        with:
          role-to-assume: ${{ vars.AWS_ROLE_ARN }}
          aws-region: ${{ vars.AWS_REGION }}
          mask-aws-account-id: true

      - id: ecr
        uses: aws-actions/amazon-ecr-login@v2

      # tags are immutable, so a re-run must not push the same SHA again
      - id: image
        run: |
          echo "ref=${{ steps.ecr.outputs.registry }}/shortner:${{ github.sha }}" >> "$GITHUB_OUTPUT"
          if docker manifest inspect "${{ steps.ecr.outputs.registry }}/shortner:${{ github.sha }}" >/dev/null 2>&1; then
            echo "exists=true" >> "$GITHUB_OUTPUT"
          fi

      - uses: docker/setup-buildx-action@v3

      - uses: docker/build-push-action@v6
        if: steps.image.outputs.exists != 'true'
        with:
          context: .
          push: true
          tags: ${{ steps.image.outputs.ref }}

      - name: Deploy to EKS
        run: |
          aws eks update-kubeconfig --name shortener --region "${{ vars.AWS_REGION }}"
          (cd k8s/overlays/prod && kustomize edit set image "shortener=${{ steps.image.outputs.ref }}")
          kubectl apply -k k8s/overlays/prod
          kubectl -n shortener rollout status deploy/shorten-api --timeout=180s
          kubectl -n shortener rollout status deploy/redirect --timeout=180s
````

## `.gitignore`

````
# Python-generated files
__pycache__/
*.py[oc]
build/
dist/
wheels/
*.egg-info

#infra
.terraform/
*.tfstate
*.tfstate.*

# Virtual environments
.venv
.env

# real secret values - never commit (the *.env.example templates are committed)
k8s/secrets/*.env

# account-specific Terraform backend settings
infra/backend.hcl
````

## `.python-version`

````
3.12
````

## `Dockerfile`

````
FROM python:3.12-slim

# uv binary, copied from its official image
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1

WORKDIR /srv

# 1) dependencies only (this layer is cached until the lock file changes)
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --frozen --no-dev --no-install-project

# 2) your code, then install the project itself
COPY README.md ./
COPY src ./src
RUN uv sync --frozen --no-dev

# 3) run as a non-root user
RUN useradd --system --uid 10001 --no-create-home app
USER 10001

ENV PATH="/srv/.venv/bin:$PATH"

EXPOSE 8001
# default = shorten service; the redirect Deployment and the flusher CronJob override this
CMD ["uvicorn", "shortener.shorten_app:app", "--host", "0.0.0.0", "--port", "8001"]
````

## `pyproject.toml`

````toml
[project]
name = "shortener"
version = "0.1.0"
description = "Add your description here"
readme = "README.md"
requires-python = ">=3.12"
dependencies = [
    "cryptography<49",
    "fastapi[standard]>=0.165.0",
    "libffx>=2.0.1",
    "psycopg[binary,pool]>=3.3.9",
    "pydantic-settings>=2.16.3",
    "redis>=8.1.0",
]

[project.scripts]
shortener = "shortener:main"

[build-system]
requires = ["uv_build>=0.13.9,<0.14.0"]
build-backend = "uv_build"

[dependency-groups]
dev = [
    "httpx>=0.28.1",
    "pytest>=9.2.0",
    "ruff>=0.17.6",
]
````
