# PacketQuay operations runbook

Run these procedures in the dedicated AWS sandbox. Keep account IDs, tokens, and keys out of the repository.

## Deploy

1. Commit to `main`. Run **Deploy PacketQuay to AWS** from the Actions tab.
2. Record the release SHA and the smoke test event ID from the job log.
3. If the job fails, open the first failing CloudFormation event or Systems Manager command in the log. Fix the cause and rerun. A rerun reuses the database, so earlier event IDs persist.

## Health checks

| Check | Command | Healthy result |
| --- | --- | --- |
| Relay liveness | `curl -fsS http://relay.packetquay.example.test:8080/healthz` from Beacon | `200` and `{"status": "ok"}` |
| Relay readiness | `curl -fsS http://relay.packetquay.example.test:8080/readyz` from Beacon | `200` and `{"status": "ready"}`. `503` means the database is unreachable. |
| Console | `curl --fail --cacert /opt/packetquay/lab-ca.pem https://console.packetquay.example.test/readyz` from Beacon | `200` |
| End to end | `python3 /opt/packetquay/app/beacon/beacon.py --relay http://relay.packetquay.example.test:8080 --console https://console.packetquay.example.test --ca /opt/packetquay/lab-ca.pem` | JSON containing the event ID and `received_at` |

Open the shell on a node with Session Manager. The nodes have no inbound SSH.

## Service logs and restarts

| Node | Service | Logs | Restart |
| --- | --- | --- | --- |
| Console | `packetquay-console` | `sudo journalctl -u packetquay-console` | `sudo systemctl restart packetquay-console` |
| Relay | `packetquay-relay` | `sudo journalctl -u packetquay-relay --since '15 minutes ago'` | `sudo systemctl restart packetquay-relay` |

Console access log lines appear in the journal under the `packetquay_console` tag: `sudo journalctl -t packetquay_console`. Validate the console configuration before a restart with `sudo nginx -t -c /opt/packetquay/app/console/nginx.conf`.

## Common failures

| Symptom | Likely cause | Action |
| --- | --- | --- |
| Instance never registers with Systems Manager | NAT gateway, route, or IAM instance profile problem | Check the application route table for the NAT route and the instance role for `AmazonSSMManagedInstanceCore`. |
| Relay `/readyz` returns 503 | Database security group, RDS state, or credentials | Confirm the database group allows the Relay group on 5432. Check the RDS instance status. Rerun the deploy to resynchronize the application password. |
| Beacon gets a timeout from Relay | Security group rule removed or Relay stopped | Compare against the relay inbound rule for the Beacon and Console groups, then check `ss -lntp` on Relay. |
| HTTPS fails with a trust error | Beacon holds an old lab CA | Rerun the deploy. The workflow copies the current CA to Beacon. |
| Console certificate expiry | The server certificate lasts 90 days | Rerun the deploy. `scripts/tls.sh` reissues the CA and certificate when less than a day remains. |

## Tear down

Run **Tear down PacketQuay in AWS** from `main` and type `DELETE` in the confirmation field. The workflow runs `scripts/teardown.sh`, which deletes `packetquay-nodes`, then `packetquay-database`, then `packetquay-foundation`. It skips stacks that are already gone and stops on the first failed deletion. The database template deletes synthetic lab data.

The setup stack and artifact bucket remain. For full cleanup, empty the artifact bucket and delete the setup stack in CloudFormation. Review billing for retained or manually created resources. The setup stack must be updated once to grant the deployment role stack deletion rights before the first teardown run.
