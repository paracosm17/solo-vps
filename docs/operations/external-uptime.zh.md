# 5. 接收应用不可用通知

为[第 2 章](first-app.md)中的公开应用配置外部可用性监控。监控运行在 VPS 之外。本指南使用 **UptimeRobot Free**，每 5 分钟执行一次检查，并从第二个地点确认失败。参见 [UptimeRobot 免费监控](https://uptimerobot.com/free-uptime-monitoring/)。

<div class="solo-delivery-flow" role="list" aria-label="外部可用性监控如何工作">
  <div role="listitem"><span>1</span><div><strong>UptimeRobot · 互联网</strong><p>每隔几分钟访问公开的 /healthz。</p></div></div>
  <div role="listitem"><span>2</span><div><strong>应用 · VPS</strong><p>公开路由和应用正常时返回 HTTP 200。</p></div></div>
  <div role="listitem"><span>3</span><div><strong>邮件 · VPS 外部</strong><p>收到 DOWN 告警，恢复后收到 UP 通知。</p></div></div>
</div>

## 1. 选择公开的健康检查地址

在工作站浏览器中打开应用的 HTTPS 健康检查地址。对于示例应用，请使用自己的域名加上 `/healthz`，例如 `https://app.example.com/healthz`。应返回 HTTP 200。请使用 TCP `443` 上的最终公开地址，保持 Coolify 管理端口 `8000/6001/6002` 私有。给自己的应用添加健康检查时，请在应用就绪、可以响应流量时返回 `200`，并确保 URL 和响应中不含密钥或其他敏感信息。

## 2. 创建监控并测试邮件

1. 登录 [UptimeRobot](https://uptimerobot.com/)，打开 **Monitors** 并选择 **New Monitor**。
2. 选择 **HTTP(s)**，填写完整的健康检查地址，然后设置名称，例如 `solo-vps-demo`。使用 5 分钟的间隔。如果界面提供超时设置，先设为 10 秒。
3. 为该监控关联一个有效的邮件 **Alert Contact**，启用 **Down** 和 **Up** 事件。保存并等待 **Up**。
4. 打开该监控并选择 **Test Notification**。选中已关联的联系人，确认收到 **DOWN** 和 **UP** 两封模拟通知。发送成功提示只确认服务收到了发送请求。如果邮件缺失，请检查垃圾邮件。参见 [UptimeRobot 通知测试](https://help.uptimerobot.com/en/articles/11602913-how-to-test-notifications-in-uptimerobot-quick-guide)。

## 3. 在示例应用上测试故障

只使用示例应用或可以安全停止的临时应用。

1. 确认监控显示 **Up**。在 Coolify 中打开示例应用并选择 **Stop**。
2. 刷新公开的健康检查地址，确认请求失败。等待 **Down** 和故障邮件。下一次定期探测失败后，监控服务还会重试以确认故障。
3. 在 Coolify 中选择 **Start**，确认公开的健康检查地址再次返回 HTTP 200。
4. 等待 **Up** 和恢复邮件。保持监控启用。

如果应用已停而监控仍显示 **Up**，请检查事件历史和准确的探测地址。如果状态已经变化却没有收到邮件，请检查联系人的有效性、关联情况、启用的事件和垃圾邮件。

## 维护时如何使用监控

常规发布期间保持监控开启。如果在计划维护时暂停了监控，请在维护结束后立即选择 **Resume**，并确认状态回到 **Up**。参见[故障处理和维护](incidents-and-maintenance.md)。

停止示例应用可以验证外部探测和邮件投递。完整的 VPS 关机演练仅在临时测试服务器上进行，并通过外部监控确认故障和恢复两种状态。如需在控制端查看仓库的监控策略，又不发送网络请求，请运行：

```bash
read -r -p 'Public HTTPS health URL: ' HEALTH_URL
make uptime-plan UPTIME_HEALTH_URL="$HEALTH_URL"
```

确认两类通知都能送达后，可以继续配置[异地备份](offsite-backups.md)。
