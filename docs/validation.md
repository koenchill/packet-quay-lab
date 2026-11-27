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

## AWS verification status

The GitHub workflow and templates are included. A live AWS deployment was outside this verification run. The first sandbox run is the remaining check for IAM policy behavior, regional resource availability, private DNS, Systems Manager registration, and security group behavior. The workflow runs an in-VPC HTTPS smoke test after deployment. Use the lab drills to record the AWS network checks.
