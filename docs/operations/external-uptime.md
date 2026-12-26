# 5. Get notified when the application is down

Set up an external uptime monitor for the public application from [chapter 2](first-app.md). The monitor runs outside the VPS. This guide uses **UptimeRobot Free**, which checks every 5 minutes and confirms a failed check from a second location. See [UptimeRobot Free monitoring](https://uptimerobot.com/free-uptime-monitoring/).

<div class="solo-delivery-flow" role="list" aria-label="How external uptime monitoring works">
  <div role="listitem"><span>1</span><div><strong>UptimeRobot · internet</strong><p>Opens the public /healthz every few minutes.</p></div></div>
  <div role="listitem"><span>2</span><div><strong>Application · VPS</strong><p>Returns HTTP 200 while public routing and the application work.</p></div></div>
  <div role="listitem"><span>3</span><div><strong>Email · off VPS</strong><p>Receives DOWN and then UP after recovery.</p></div></div>
</div>

## 1. Choose the public health URL

Open your application’s HTTPS health endpoint in a workstation browser. For the demo, use your domain followed by `/healthz`, for example `https://app.example.com/healthz`. Expect HTTP 200. Use the final public URL on TCP `443` and leave Coolify ports `8000/6001/6002` private. If you create a health endpoint in your own application, return `200` when it can serve traffic. Keep secrets out of the URL and response.

## 2. Create the monitor and test email

1. Sign in to [UptimeRobot](https://uptimerobot.com/), open **Monitors** and select **New Monitor**.
2. Choose **HTTP(s)**, enter the complete health URL and name it, for example `solo-vps-demo`. Use the 5-minute interval. If the UI shows a timeout, start with 10 seconds.
3. Attach an active email **Alert Contact** to the monitor and enable **Down** and **Up** events. Save and wait for **Up**.
4. Open the monitor and choose **Test Notification**. Select the attached contact and confirm receipt of both simulated messages, **DOWN** and **UP**. The sent confirmation records submission. Check Spam/Junk for missing messages. See [UptimeRobot notification testing](https://help.uptimerobot.com/en/articles/11602913-how-to-test-notifications-in-uptimerobot-quick-guide).

## 3. Test an outage on the demo

Use only the demo or a disposable application you can safely stop.

1. Verify the monitor is **Up**. In Coolify, open the demo application and select **Stop**.
2. Refresh the public health URL to confirm the request fails. Wait for **Down** and the outage email. After the next scheduled check, the service makes confirmation retries.
3. In Coolify, select **Start** and confirm the public health URL returns HTTP 200 again.
4. Wait for **Up** and the recovery email. Leave the monitor enabled.

If the monitor stays **Up** while the application is stopped, inspect its incident history and exact URL. If its state changes but mail is missing, check the active contact, monitor attachment, event choices and Spam/Junk.

## Use the monitor during maintenance

Keep monitoring enabled for ordinary releases. If you pause it during planned maintenance, **Resume** it immediately afterward and confirm **Up**. See [Incidents and maintenance](incidents-and-maintenance.md).

A demo stop confirms external detection and email delivery. Exercise a full VPS shutdown only on a disposable/test server and confirm both states using the external monitor. To inspect the repository policy from the controller without a network request, run:

```bash
read -r -p 'Public HTTPS health URL: ' HEALTH_URL
make uptime-plan UPTIME_HEALTH_URL="$HEALTH_URL"
```

Continue with [off-site backups](offsite-backups.md) once both notifications have been verified.
