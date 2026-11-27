# PacketQuay Lab

A personal Linux and AWS networking project. Event Beacon sends a synthetic event to Signal Relay, which writes it to PostgreSQL. Quay Console then retrieves the same event over HTTPS.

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
| PostgreSQL | Private encrypted single-AZ RDS | RDS endpoint from the database stack |

The lab also uses a private Route 53 zone, three application security groups, one database security group, and Systems Manager for operator access. A NAT gateway provides outbound access for AWS APIs and package installs.

**Network exposure**
- Signal Relay, Event Beacon, and the database stay private.
- Quay Console is in the public subnet with an Elastic IP. Port 443 is closed to the internet unless you set `CONSOLE_ALLOWED_CIDR`.
- Session Manager access works either way.

**Data and security**
- The lab stores synthetic events only.
- The internal HTTP API is protected by security group rules.
- The console and database paths use TLS.

## AWS architecture

```mermaid
flowchart TB
    user(["Operator workstation<br/>CONSOLE_ALLOWED_CIDR"])
    net(["Internet"])
    ssm["Systems Manager<br/>Session Manager"]

    subgraph vpc["VPC 10.42.0.0/16 (us-east-1)"]
        igw["Internet gateway"]
        dns["Route 53 private zone<br/>packetquay.example.test"]

        subgraph az1["Availability Zone 1"]
            subgraph pub["Public subnet 10.42.0.0/24<br/>route 0.0.0.0/0 to internet gateway"]
                console["Quay Console EC2<br/>10.42.0.10 + Elastic IP<br/>sg: Console"]
                nat["NAT gateway<br/>Elastic IP"]
            end
            subgraph app["App subnet 10.42.10.0/24<br/>route 0.0.0.0/0 to NAT gateway"]
                relay["Signal Relay EC2<br/>10.42.10.20<br/>sg: Relay"]
                beacon["Event Beacon EC2<br/>10.42.10.30<br/>sg: Beacon"]
            end
            dba["DB subnet A 10.42.20.0/24<br/>local routes only"]
        end

        subgraph az2["Availability Zone 2"]
            dbb["DB subnet B 10.42.21.0/24<br/>local routes only"]
        end

        rds[("RDS PostgreSQL<br/>private, encrypted, single AZ<br/>sg: Database")]
    end

    user -->|"HTTPS 443"| igw
    igw --> console
    beacon -->|"HTTPS 443"| console
    beacon -->|"HTTP 8080"| relay
    console -->|"HTTP 8080"| relay
    relay -->|"PostgreSQL TLS 5432"| rds
    rds -.-|"DB subnet group"| dba
    rds -.-|"DB subnet group"| dbb
    app -->|"outbound only"| nat
    nat --> igw
    igw --> net
    ssm -.->|"operator shell and port forwarding"| console
    ssm -.-> relay
    ssm -.-> beacon
```

How it fits together:

- **Public subnet:** holds Quay Console and the NAT gateway. The console's security group opens port 443 only to `CONSOLE_ALLOWED_CIDR` and to Event Beacon.
- **App subnet:** holds Signal Relay and Event Beacon, with no public IPs. They reach the internet only through the NAT gateway, for package installs and AWS APIs.
- **Database subnets:** the RDS instance uses two subnets in different Availability Zones, as RDS requires. They have no route to the internet.
- **Security groups:** the only allowed flows are Beacon to Console on 443, Beacon and Console to Relay on 8080, and Relay to the database on 5432.
- **Stacks:** `foundation` creates the VPC, subnets, gateways, security groups, and DNS zone. `database` creates the RDS instance and its secrets. `nodes` creates the three instances, the Elastic IP, and the DNS records.

## Deploy from GitHub

1. Copy the repository contents, including `.github/`, into a GitHub repository. Use `main` as the deployment branch, and review changes to it because the workflow runs code in AWS.
2. In a dedicated AWS sandbox, create or reuse the IAM OIDC provider for `https://token.actions.githubusercontent.com` with audience `sts.amazonaws.com`, and copy its ARN. Choose a Region with at least two Availability Zones and support for EC2 `t3.micro` and RDS `db.t4g.micro`. Set an AWS budget alert before you provision anything.
3. Deploy `infra/setup.json` once in CloudFormation, using an authorized AWS setup identity.
   - Supply `GitHubProviderArn` and the exact `GitHubSubject` for your repository and `main` branch.
   - Use `repo:OWNER/REPO:ref:refs/heads/main` for most repositories. If your repository uses immutable claims, use `repo:OWNER@OWNER-ID/REPO@REPO-ID:ref:refs/heads/main`.
   - Confirm IAM resource creation. The stack creates the artifact bucket and the deployment and execution roles. The execution policy is meant for an isolated sandbox and can create resources in the chosen Region.
4. In GitHub, go to Settings → Secrets and variables → Actions → Variables. Add the setup stack outputs as variables, as in the table below. Deployments use temporary AWS credentials, so keep account values out of committed files.
5. Go to Actions → Deploy PacketQuay to AWS → Run workflow, and run it from `main`. The workflow:
   - publishes the release bundle to private S3
   - deploys the foundation, database, and nodes stacks, in that order
   - installs the release through Systems Manager
   - runs the end-to-end test from Event Beacon

   Read the smoke test event ID in the job log. A later deploy that reuses the database keeps earlier event IDs.

| Setup output | GitHub variable |
| --- | --- |
| ARTIFACTBUCKET | ARTIFACT_BUCKET |
| CFNROLEARN | CFN_ROLE_ARN |
| AWSDEPLOYROLEARN | AWS_DEPLOY_ROLE_ARN |
| AWSACCOUNTID | AWS_ACCOUNT_ID |
| AWSREGION | AWS_REGION |

**Optional variable:** `CONSOLE_ALLOWED_CIDR`, such as `203.0.113.7/32`, lets that address reach Quay Console directly on its Elastic IP instead of through the tunnel. Without it, port 443 stays closed to the internet. Read the [operations runbook](docs/operations.md) before you use it.

**Pinned AMI:** the nodes stack uses a fixed Amazon Linux 2023 AMI for `us-east-1`. `scripts/deploy.sh` passes it as `Ami`, and `NODE_AMI_ID` overrides it. Following the latest AMI would replace every instance on a new release, and the fixed private IPs would then collide. Update the pin when you want a newer image. It is region-specific, so change it if you deploy elsewhere.

**If the workflow fails:** open the run log and find the first failing CloudFormation resource event or Systems Manager command. If an instance stays offline, check EC2 agent connectivity and the NAT gateway. See [AWS OIDC setup](https://docs.github.com/en/actions/how-tos/secure-your-work/security-harden-deployments/oidc-in-aws) and [OIDC subject formats](https://docs.github.com/en/actions/reference/security/oidc).

## Open Quay Console

1. Start a Session Manager shell on the console instance and print the **public** lab CA with `sudo cat /etc/packetquay/tls/ca.pem`. Save it locally as `lab-ca.pem`.
2. With the AWS CLI and Session Manager plugin, open a tunnel in one terminal:

   ```bash
   aws ssm start-session --target "$CONSOLE_INSTANCE_ID" \
     --document-name AWS-StartPortForwardingSession \
     --parameters '{"portNumber":["443"],"localPortNumber":["8443"]}'
   ```

3. In another terminal, check the name, trust, and reachability through the tunnel:

   ```bash
   curl --fail --cacert lab-ca.pem \
     --connect-to console.packetquay.example.test:443:127.0.0.1:8443 \
     https://console.packetquay.example.test/readyz
   ```

4. To test in a browser, add `127.0.0.1 console.packetquay.example.test` to your hosts file and trust the lab CA in the test browser profile. While the tunnel runs, open `https://console.packetquay.example.test:8443` and enter the event ID from Actions.
5. When you finish, remove the hosts entry and the CA trust.

Replacing the console or renewing its certificate issues a new CA. The workflow copies it to Beacon for the smoke test. See [Session Manager port forwarding](https://docs.aws.amazon.com/systems-manager/latest/userguide/session-manager-working-with-sessions-start.html).

## Practice and testing

[Networking drills](docs/lab.md) cover FQDNs, resolver behavior, security groups, listeners, TLS, and database readiness.

Run the portable checks with `bash scripts/check.sh`. You need Python 3, Bash, Node.js, OpenSSL, and `jq`. Without `jq`, the deploy tests are skipped. The suite uses temporary files, loopback services, and a simulated AWS CLI. Install `cfn-lint` to validate the stack templates.

**Optional PostgreSQL test.** It needs:
- a disposable TLS-enabled Postgres server and the app requirements
- a `packetquay` database owned by a `pqadmin` login with CREATEROLE, and the test password `localtestpassword`
- `PACKETQUAY_TEST_POSTGRES=1`, plus `PQ_DB_HOST`, `PQ_DB_CA`, and optionally `PGPORT` and `PGHOSTADDR`

**Optional NGINX integration test.** Set `PACKETQUAY_TEST_NGINX` to the NGINX executable and, if needed, `PACKETQUAY_MIME_TYPES` to its MIME types file. The test uses loopback ports and temporary certificates. See [validation results](docs/validation.md).

**Database credentials.** During release installation, the relay instance uses the RDS administrator secret to create the restricted application login and sync its password. The running service connects as the application login. This keeps the sandbox compact. If you need tighter credential isolation, move database initialization to a separate, short-lived operator or task.

## Stop lab spend

1. Update the setup stack with the current `infra/setup.json`, so the deployment role can delete stacks.
2. Go to Actions → Tear down PacketQuay in AWS, run it from `main`, and type `DELETE`. The workflow deletes `packetquay-nodes`, then `packetquay-database`, then `packetquay-foundation`, and waits for each deletion. You can also delete those three stacks manually in that order.
3. For full cleanup, empty the artifact bucket and delete the setup stack. The setup stack otherwise stays for future runs and keeps release artifacts for 30 days.
4. Review billing and check for retained or manually created resources.

The database template deletes synthetic lab data when it is deleted or replaced. See the [operations runbook](docs/operations.md) for health checks and troubleshooting.

Keep account-specific evidence, access tokens, credentials, and private keys out of the public repository.
