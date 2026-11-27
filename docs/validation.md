# Validation results

The ZIP was verified in a local Linux environment. The test suite passed all 11 checks with the optional NGINX and PostgreSQL checks enabled.

| Area | Result |
| --- | --- |
| Event API | Submitted and retrieved a synthetic event. A duplicate preserved the original receipt. Invalid events returned 400 and unknown events returned 404. |
| Dependency behavior | When the database failed, relay liveness stayed healthy and readiness returned 503. |
| NGINX and HTTPS | Real NGINX passed its configuration check, served the UI and JavaScript, proxied HTTPS event readback, and rejected writes through the UI. Certificate tests checked trusted hostname validation and rejected an untrusted certificate and a hostname mismatch. |
| PostgreSQL 16.10 | Bootstrapped a restricted login from a non-superuser database owner with role creation rights. Verified encrypted connections, rejection of an incorrect DB hostname, and persistence after a repeat initialization. |
| Remote workflow | A simulated AWS CLI confirmed foundation → database → nodes → install → verify ordering. A wrong AWS account stopped the workflow before changes. A failed remote install blocked the smoke test and success message. |
| Static checks | Bash and JavaScript parsed successfully. All four CloudFormation templates passed cfn-lint. |

The PostgreSQL test exposed a password quoting failure in the original initialization. The build now uses psycopg SQL composition and keeps database error details out of deployment logs. The workflow verifies the HTML response as well as event readback before reporting success.

## Pre-deployment QA pass

A second review covered the templates, scripts, workflows, relay, console, and tests. It ran on Ubuntu 24.04 (WSL) with Python 3.12 and a stand-in for the single `jq` call in `scripts/deploy.sh`. The suite passed 20 of 22 tests. The NGINX and PostgreSQL tests were skipped because neither is installed on that machine. All four stack templates and `infra/setup.json` passed `cfn-lint` 1.61.0. The pinned GitHub Action commits resolve to `actions/checkout` v4.2.2 and `aws-actions/configure-aws-credentials` v5.1.1, and `psycopg[binary]==3.2.13` is available on PyPI.

Changes from the review:

| Area | Change |
| --- | --- |
| Relay | A stalled upload now returns 400 on Python 3.9, the Amazon Linux 2023 default, where `socket.timeout` is not `TimeoutError`. |
| Remote installs | `deploy.sh` validates `AWS_REGION` and exports `AWS_DEFAULT_REGION` to the node, so the AWS CLI calls in `install.sh` and `init_db.py` do not depend on region discovery. |
| systemd units | `RestartSec=5` and no start limit, so Relay and Console recover when the database or DNS is not ready at boot. The relay unit file is no longer created with mode 0600. |
| IAM | The CloudFormation execution role can call `secretsmanager:GetRandomPassword`, which `GenerateSecretString` needs. The deploy role can call `ssm:GetParameters` for the AMI parameter. Update the setup stack before the first deployment. |
| Console | NGINX serves only `index.html`, `console.js` and `style.css`, so `nginx.conf` is no longer downloadable. It also sends `nosniff`, frame denial, a same-origin content security policy, and hides the server version. These rules are covered by the NGINX integration test, which was not run in this pass. Run it before the first deployment. |
| Artifact bucket | A bucket policy denies requests that do not use TLS. |
| Tests | New HTTP edge case and Python 3.9 syntax tests, region tests for the deploy script, and teardown tests. |

## AWS verification status

The GitHub workflow and templates are included. A live AWS deployment was outside this verification run. The first sandbox run is the remaining check for IAM policy behavior, regional resource availability, private DNS, Systems Manager registration, and security group behavior. The workflow runs an in-VPC HTTPS smoke test after deployment. Use the lab drills to record the AWS network checks.
