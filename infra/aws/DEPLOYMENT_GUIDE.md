# DocuMind AI — AWS Deployment & Monitoring Guide (Phase 11)

> [!IMPORTANT]
> **Cost-Safety Policy:** Zero paid AWS resources have been provisioned. Follow this blueprint only after setting an **AWS Billing Budget Alert** and explicitly approving costs.

---

## 1. Recommended Production Architecture

```mermaid
flowchart LR
    U["User Browser"] -->|"HTTPS (TLS 1.3)"| CF["CloudFront + S3 Static SPA"]
    U -->|"HTTPS /api/*"| ALB["Application Load Balancer + ACM TLS"]
    ALB --> API["ECS Fargate: FastAPI (api)"]
    API --> RDS[("Amazon RDS PostgreSQL 16 (pgvector)")]
    API --> REDIS[("Amazon ElastiCache Redis 7")]
    API --> S3[("Amazon S3 Private Bucket (SSE-S3)")]
    API --> LLM["LLM Endpoint (Ollama GPU EC2 / Bedrock / OpenAI-compatible)"]
    REDIS --> WORKER["ECS Fargate: Celery Worker"]
    WORKER --> S3
    WORKER --> RDS
    API --> CW["CloudWatch Logs & Alarms"]
    WORKER --> CW
```

### Component Mapping (Local → AWS)

| Local Component | Production AWS Service | Why |
| --- | --- | --- |
| Nginx Frontend (`:8080`) | S3 + CloudFront (or ECS Nginx) | Low latency global CDN, automatic HTTPS |
| FastAPI (`api`) | ECS Fargate (behind ALB) | Serverless container scaling, zero EC2 patching |
| Celery Worker (`worker`) | ECS Fargate service | Independent CPU/memory scaling from API |
| PostgreSQL 16 + `pgvector` | Amazon RDS PostgreSQL 16 | Managed backups, Multi-AZ failover, `pgvector` supported |
| Redis 7 | Amazon ElastiCache Redis | Managed HA broker & rate-limit store |
| Local `storage/uploads` | Private Amazon S3 bucket | Block public access, SSE-S3 encryption, lifecycle rules |
| `.env` secrets | AWS Secrets Manager / SSM Parameter Store | Never bake secrets into Docker images |
| Ollama (`qwen2.5:7b`) | GPU EC2 (`g5.xlarge` / Spot) or Amazon Bedrock | Via existing `LLMClient` abstraction |
| JSON stdout logs | Amazon CloudWatch Logs | Request-ID searchable logs + metric filters |

---

## 2. Step-by-Step Deployment Checklist (When Approved)

1. **Networking (VPC):**
   - Public subnets: ALB / NAT Gateway.
   - Private subnets: ECS tasks (`api`, `worker`), RDS PostgreSQL, ElastiCache Redis.
   - Security Groups: RDS allows `5432` **only** from `api` & `worker` SGs; Redis allows `6379` **only** from `api` & `worker` SGs.
2. **S3 Bucket Hardening:**
   - Enable *Block All Public Access*, SSE-S3 (`AES256`) encryption, versioning, and bucket policy requiring HTTPS (`aws:SecureTransport: true`).
   - Swap `LocalStorageBackend` with an S3 implementation satisfying the existing `StorageBackend` protocol (`save`, `read_bytes`, `delete`, `exists`).
3. **Database Initialization:**
   - Create RDS PostgreSQL 16 instance, enable `vector` extension (`CREATE EXTENSION IF NOT EXISTS vector;`), and run `alembic upgrade head` as a one-off ECS migration task before starting new API revisions.
4. **Secrets & Production Environment Variables:**
   - `APP_ENV=production` (enforces strong random `JWT_SECRET_KEY >= 32 chars` and `COOKIE_SECURE=true` automatically in `app/core/config.py`).
   - `BACKEND_CORS_ORIGINS=https://your-domain.example.com`.
5. **CI/CD via GitHub Actions + OIDC:**
   - Authenticate GitHub Actions using an IAM OIDC role (zero long-lived AWS access keys in GitHub Secrets).
   - Pipeline builds images → pushes immutable SHA tags to Amazon ECR → updates ECS task definitions → waits for ALB health check (`/api/v1/health/live`) stability.
6. **Monitoring & Alarms (CloudWatch):**
   - Log metric filter on `"level": "ERROR"` → Alarm if > 5 errors in 5 minutes.
   - ALB `HTTPCode_Target_5XX_Count` alarm.
   - RDS `FreeStorageSpace` < 20% and `CPUUtilization` > 80%.
   - Celery/Redis queue depth (`LLEN celery`) alarm to trigger worker autoscaling.
   - Budget alarm at **\$10 / \$25 / \$50**.
