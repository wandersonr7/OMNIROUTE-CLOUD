# AWS Test Deployment

OmniRoute was deployed to AWS on December 25, 2026 with the Terraform code in this repository, tested, and removed the same day. The run used commit `fada499` in `us-east-2` with the mock provider and no real API keys.

## Resources

Terraform created 22 resources: a VPC with two public subnets, an Application Load Balancer, an ECS Fargate service with one task (0.25 vCPU, 512 MB), an ECR repository, a DynamoDB table, a CloudWatch log group, IAM roles and security groups.

The run set `container_port=8080` on the command line because the Terraform default was wrong. That was the first defect the deployment exposed.

## Test results

| Test | Result |
| --- | --- |
| `GET /health` through the load balancer | 200 |
| Chat completion with the mock provider | 200 |
| Request for OpenAI with no key configured | 200, served by the mock provider through failover |
| Chat request with an empty message list | 422 |
| 40 chat requests sent in sequence, limit of 30 per minute | 28 returned 200, 12 returned 429 (two earlier requests counted toward the limit) |
| Direct request to the task's public IP on port 8080 | Timed out, blocked by the security group |
| Request ID sent by the client | Returned in the response header and found in CloudWatch Logs |

## Defects found and fixed

| Defect | Fix in commit `3a53fc7` |
| --- | --- |
| Terraform defaulted to port 8000; the container listens on 8080 | Default changed to 8080 |
| The rate limiter saw the load balancer address, so all clients shared one limit | Uvicorn now reads the client address from `X-Forwarded-For`, trusted only from the VPC range |
| The ECR scan reported 2 critical and 6 high findings in Debian packages | Base image changed to Alpine; a local Docker Scout scan reports 0 critical and 0 high |
| The application never used the DynamoDB table | Table and its IAM policy removed |

The fixes passed 23 automated tests, local container checks and a Terraform plan against AWS. The fixed version has not been deployed to AWS.

## Cleanup

The first `terraform destroy` stalled on the Internet Gateway while the load balancer still held public addresses in the VPC. Deleting the load balancer with the AWS CLI and running `terraform destroy` again removed the remaining 13 resources. A Container Insights log group that ECS had created outside Terraform was deleted by hand.

A final check in `us-east-2` returned no load balancers, ECS clusters, ECR repositories, DynamoDB tables, log groups or Elastic IPs.

## Limitations

- The endpoint used HTTP. There was no TLS certificate or custom domain.
- The API has no authentication.
- One task ran, so the test did not cover scaling or loss of an Availability Zone.
- Rate limits are stored in memory and are not shared between tasks.
