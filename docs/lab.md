# PacketQuay networking drills

Use the deployed sandbox. Record the client, FQDN, port, expected result, actual result, corrective change, and retest. Change one setting per drill and restore the baseline before proceeding.

## 1. Identify the client and route

Run on Beacon:

```bash
hostnamectl
ip -br addr
ip route get 10.42.10.20
cat /etc/resolv.conf
grep '^hosts:' /etc/nsswitch.conf
```

Identify the active interface and route. In AWS, compare the application route table with the database route table. Locate the path to the NAT gateway and the VPC local route. A route identifies the path. A security group controls whether a flow is allowed.

## 2. Compare Linux lookups and DNS

```bash
getent ahostsv4 relay.packetquay.example.test
dig relay.packetquay.example.test. A
dig @169.254.169.253 portal.packetquay.example.test. A
dig @169.254.169.253 missing.packetquay.example.test. A
```

Compare the DNS record, TTL, alias, and response status. From Beacon, temporarily map the relay name to an unused test IP in `/etc/hosts`. Compare `getent` and `dig` again, then remove the override. An override is local to one machine. For a stale record exercise, change a disposable DNS record and compare cached responses before and after the TTL. Keep the relay record intact.

## 3. Separate reachability from listener health

From Beacon:

```bash
curl -v --connect-timeout 3 http://relay.packetquay.example.test:8080/healthz
```

From Relay:

```bash
sudo ss -lntp
sudo journalctl -u packetquay-relay --since '15 minutes ago'
```

Temporarily remove only the Beacon inbound source rule on the relay security group. Look for a timeout from Beacon while the relay still listens. Restore the exact rule. Then stop the relay service briefly and compare the result for a reachable host without a listener. Restart the service and verify from Beacon.

## 4. Check TLS independently of DNS

From Beacon, test the right name with the CA, then compare with a request using the private IP as the hostname:

```bash
CA=/opt/packetquay/lab-ca.pem
curl --fail --cacert "$CA" https://console.packetquay.example.test/healthz
curl --cacert "$CA" https://10.42.10.10/healthz
openssl s_client -connect 10.42.10.10:443 \
  -servername console.packetquay.example.test \
  -verify_hostname console.packetquay.example.test \
  -CAfile "$CA" -verify_return_error </dev/null
```

The named check should succeed. The IP check should fail hostname validation. Repeat the named check without the lab CA to observe a trust failure on a client without the CA installed. If the UI stays down after deployment, check `sudo nginx -t -c /opt/packetquay/app/console/nginx.conf` and `sudo journalctl -u packetquay-console` on Console.

## 5. Isolate an RDS dependency failure

In the AWS console, remove the inbound rule on the database security group whose source is the Relay security group. Send requests through Console. Expect `/healthz` to report a live relay and `/readyz` to return 503 when the database becomes unreachable. Restore the rule and check readiness again. Retrieve the original event ID to show that network recovery preserved data.

## 6. Redeploy remotely

Commit a console text change. Run the workflow and record the release SHA and new event ID. Open both the prior event and the new event in Quay Console. Capture sanitized evidence, then follow the teardown order in the README.
