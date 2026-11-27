# PacketQuay Lab

A personal Linux and AWS networking project. Event Beacon sends a synthetic event to Signal Relay. Signal Relay writes to PostgreSQL. Quay Console retrieves the same event over HTTPS.

```mermaid
flowchart LR
    B["Event Beacon"] -->|HTTP 8080| R["Signal Relay"]
    R -->|PostgreSQL TLS 5432| D["Private RDS"]
    B -->|HTTPS 443| C["Quay Console"]
    C -->|Read requests 8080| R
```

## What you build

| Component | Placement | Name |
| --- | --- | --- |
| Quay Console | Amazon Linux EC2 in the public subnet with an Elastic IP, 10.42.0.10 | console.packetquay.example.test |
| Signal Relay | Private Amazon Linux EC2, 10.42.10.20 | relay.packetquay.example.test |
| Event Beacon | Private Amazon Linux EC2, 10.42.10.30 | beacon.packetquay.example.test |
| PostgreSQL | Private encrypted Single AZ RDS | RDS endpoint from the database stack |

The lab uses a private Route 53 zone, three application security groups, one database security group, and Systems Manager for operator access. A dedicated NAT gateway supplies outbound access for AWS APIs and package installs. The repository is suitable for public viewing. Signal Relay, Event Beacon, and the database stay private. Quay Console sits in the public subnet with an Elastic IP, but port 443 stays closed to the internet unless you set `CONSOLE_ALLOWED_CIDR`. Session Manager access works either way. The lab stores synthetic events only. It uses security group restrictions for the internal HTTP API and TLS for the console and database paths.

## Deploy from GitHub

1. Extract the ZIP and add the contents of `packetquay-lab/`, including `.github/`, to the root of your GitHub repository. Use `main` for the deployment branch. Review changes to that branch because the workflow runs code in AWS.
2. In a dedicated AWS sandbox, create or reuse the IAM OIDC provider for `https://token.actions.githubusercontent.com`, with audience `sts.amazonaws.com`. Copy its ARN. Use an AWS Region with at least two available Availability Zones, EC2 `t3.micro` and RDS `db.t4g.micro` support. Set an AWS budget alert before provisioning.
3. Deploy `infra/setup.json` once with CloudFormation under an authorized AWS setup identity. Supply `GitHubProviderArn` and the exact `GitHubSubject` for your repository and main branch. Older repositories commonly use `repo:OWNER/REPO:ref:refs/heads/main`. Repositories using immutable claims use `repo:OWNER@OWNER-ID/REPO@REPO-ID:ref:refs/heads/main`. Use the applicable format for your repository. Confirm IAM resource creation. The setup stack creates the artifact bucket and the deployment and execution roles. The execution policy is intended for an isolated sandbox and grants resource creation permissions within the chosen Region.
4. Under GitHub repository Settings → Secrets and variables → Actions → Variables, add the setup stack outputs as shown below. The AWS deployment uses temporary credentials. Leave the account values out of committed files.
5. Open Actions → Deploy PacketQuay to AWS → Run workflow from `main`. Read the smoke test event ID in the job log. The workflow publishes the release bundle to private S3, deploys foundation then database then nodes, installs the release through Systems Manager, and runs the end to end test from Event Beacon. Repeat after committing a small console change. An update that reuses the database preserves prior event IDs.

| Setup output | GitHub variable |
| --- | --- |
| ARTIFACTBUCKET | ARTIFACT_BUCKET |
| CFNROLEARN | CFN_ROLE_ARN |
| AWSDEPLOYROLEARN | AWS_DEPLOY_ROLE_ARN |
| AWSACCOUNTID | AWS_ACCOUNT_ID |
| AWSREGION | AWS_REGION |

Optionally add the variable `CONSOLE_ALLOWED_CIDR`, such as `203.0.113.7/32`, to allow that address to reach Quay Console directly on its Elastic IP instead of through the tunnel. Without it, port 443 is closed to the internet. See the [operations runbook](docs/operations.md) before using it.

The workflow fails when an instance fails to register, an install fails, or the event readback fails. On a first failure, open the run log and inspect the first failing CloudFormation resource event or Systems Manager command. Check EC2 agent connectivity and NAT if the instance stays offline. See [AWS OIDC setup](https://docs.github.com/en/actions/how-tos/secure-your-work/security-harden-deployments/oidc-in-aws) and [OIDC subject formats](https://docs.github.com/en/actions/reference/security/oidc).

## Open Quay Console

Start a Session Manager shell on the console instance and retrieve the **public** lab CA using `sudo cat /etc/packetquay/tls/ca.pem`. Save the PEM locally as `lab-ca.pem`. With the AWS CLI and Session Manager plugin, open a tunnel in one terminal:

```bash
aws ssm start-session --target "$CONSOLE_INSTANCE_ID" \
  --document-name AWS-StartPortForwardingSession \
  --parameters '{"portNumber":["443"],"localPortNumber":["8443"]}'
```

In another terminal, verify name, trust, and reachability through the tunnel:

```bash
curl --fail --cacert lab-ca.pem \
  --connect-to console.packetquay.example.test:443:127.0.0.1:8443 \
  https://console.packetquay.example.test/readyz
```

For a browser test, add `127.0.0.1 console.packetquay.example.test` to the workstation hosts file and trust the lab CA in the test browser profile. Open `https://console.packetquay.example.test:8443` while the tunnel runs. Enter the event ID from Actions. Remove the hosts entry and lab CA trust after testing. Console replacement or certificate renewal issues a new CA, which the workflow copies to Beacon for its smoke test. See [Session Manager port forwarding](https://docs.aws.amazon.com/systems-manager/latest/userguide/session-manager-working-with-sessions-start.html).

## Practice and testing

[Networking drills](docs/lab.md) covers FQDNs, resolver behavior, security groups, listeners, TLS, and database readiness. Run the portable checks with `bash scripts/check.sh` using Python 3, Bash, Node.js, OpenSSL, and jq. The suite uses temporary files, loopback services, and a simulated AWS CLI. Install `cfn-lint` to validate the stack templates. The optional PostgreSQL test requires a disposable TLS-enabled Postgres server, the app requirements, a `packetquay` database owned by a `pqadmin` login with CREATEROLE and test password `localtestpassword`, and `PACKETQUAY_TEST_POSTGRES=1`. Set `PQ_DB_HOST`, `PQ_DB_CA`, and optionally `PGPORT` and `PGHOSTADDR`.

The relay instance uses the RDS administrator secret to provision the restricted application login and synchronize its password during release installation. The running service connects as the application login. This keeps the sandbox deployment compact. An environment requiring tighter credential isolation should move database initialization to a separate, short lived operator or task.

To run the real NGINX integration, set `PACKETQUAY_TEST_NGINX` to the NGINX executable and, if needed, `PACKETQUAY_MIME_TYPES` to its MIME types file. The test uses loopback ports and temporary certificates. See [validation results](docs/validation.md).

## Stop lab spend

Run Actions → Tear down PacketQuay in AWS from `main` and type `DELETE`. The workflow deletes `packetquay-nodes`, then `packetquay-database`, then `packetquay-foundation`, and waits for each deletion. Update the setup stack with the current `infra/setup.json` first so the deployment role can delete stacks. You can also delete the three stacks manually in that order. See the [operations runbook](docs/operations.md) for health checks and troubleshooting. The database template deletes synthetic lab data on deletion or replacement. The setup stack stays available for future runs and retains release artifacts for 30 days. For full cleanup, empty the artifact bucket and delete the setup stack. Review billing and check for retained or manually created resources.

Keep account-specific evidence, access tokens, credentials, and private keys out of the public repository.
