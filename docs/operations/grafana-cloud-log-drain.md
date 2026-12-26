# Rejected Coolify-native Grafana Cloud log drain

Use this historical runbook to identify and remove an existing **Custom FluentBit** setup. It is not the maintained application-log setup. For new collection, follow [Keep application logs in Grafana](observability.md). Coolify’s ordinary **Logs** view remains available for live application output.

## Identify the experiment

The old path sent container logs to a local Fluent Bit receiver at `127.0.0.1:24224`, which forwarded logs to Grafana Cloud Loki. Grafana entries used the `service_name` label based on `COOLIFY_APP_NAME`.

In Coolify, check the local server’s **Configuration > Log Drains** for an enabled **Advanced / Custom FluentBit** configuration. In each affected application, find the **Drain Logs** setting. Record which applications opted in before removing the drain.

## Remove the collector

1. In an ordinary Coolify installation that used this experiment, disable **Drain Logs** for each opted-in application.
2. In the server’s **Configuration > Log Drains**, switch off the Custom FluentBit drain and save the configuration.
3. From the active controller checkout, verify that Coolify stopped the old collector:

```bash
make verify-observability-log-drain-disabled
```

If the check still finds a receiver or collector, review the server’s drain configuration and Coolify’s service state. Keep the listener private while you diagnose it.

## Inspect an existing instance before removing it

From the controller, run `make verify-observability-log-drain` to check Coolify-side configuration. If the loopback receiver is missing, use `make diagnose-observability-log-drain`. If the target is Grafana delivery, `make test-observability-loki` sends one synthetic record to the configured Loki endpoint. It writes to Grafana and checks the endpoint and credential path.

The historical Windows helper `.\scripts\windows\copy-observability-log-drain.ps1` puts the configuration, including the token, on the clipboard. If you need it for a disposable reproduction, paste only into the intended Coolify field and clear the clipboard afterward.

After cleanup, set up the [maintained Grafana Alloy collector](observability.md) and find one new application log entry in Grafana. Keep token revocation separate if the same policy token is still in use by another collector.
