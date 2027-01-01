# ADR-0023: Доступ агента · Agent access · 智能体访问

Status: Accepted

## Русский

Solo MCP запускается на доверенном контроллере. Агент получает шесть инструментов и привязку одного приложения. Провайдеры остаются независимыми. На запись нужна отдельная подпись владельца, живое чтение панели и хоста, а также отсутствие конкурирующего управления до проверки. После потери ответа допустима только сверка. Журнал и секреты остаются у оператора. Профиль за NAT решает отдельную задачу доставки к одному сервису. Он не меняет модель полномочий worker.

## English

Solo MCP runs on the trusted controller. The agent gets six tools for one bound application. Providers remain independent. Writes require a separate owner signature, live panel and host observations and an exclusive operator window through verification. Lost responses permit reconciliation only. The operator keeps records and secrets. A separate NAT link transports one service without changing worker authority.

## 简体中文

Solo MCP 在可信控制端运行。智能体通过六个工具管理一个绑定应用。各服务商保持独立。写入需单独的所有者签名、实时面板与主机检查，并要求直至验证完成前由单一操作者控制。响应丢失后只能核对。操作记录和密钥由运维人员保管。独立的 NAT 链路只传输一个服务，不改变工作节点权限。
