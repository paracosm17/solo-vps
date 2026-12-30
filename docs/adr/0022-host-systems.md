# ADR-0022: Как выбирается ОС · Host OS selection · 主机系统选择

Status: Accepted

## Русский

**Решение для 2.2.** Выбор ОС относится к конкретной машине и конкретной операции. Ubuntu остаётся вариантом по умолчанию. Для чистого одиночного сервера добавлен Debian 13 trixie на amd64. Переход между дистрибутивами на работающем узле в этот сценарий не входит.

**Совместимость.** Мастер сохраняет прежнее поле `ubuntu` для 24.04 (noble) и 26.04 (resolute). Debian получает отдельную запись `system` с форматом `solo-vps.system.v1`, дистрибутивом, выпуском, кодовым именем и архитектурой. Две записи одновременно недопустимы. Перед обновлением Stable исполнитель сверяет запись с ОС машины. Старые квитанции и полномочия он не переносит. Незавершённую операцию заканчивают исходной версией.

**Рабочий узел.** Формат `solo-vps.worker.v1` по-прежнему означает Ubuntu 24.04 amd64. В формате `solo-vps.worker.v2` выбор выпуска входит в подтверждение операции и привязку узла. Зарегистрированный узел сохраняет свой формат. Для смены ОС подготовьте новый узел и отдельно решите вопрос с данными.

**Обслуживание.** Для Debian проверяется активный индекс `trixie-security`. При первой установке пять пакетов Docker получают точные версии из официального источника. При неполном составе установка останавливается. Полный повтор проверяет состояние движка без переустановки пакетов. Восстановление проверяется на новой машине с тем же выпуском ОС и версией панели. Планы Mini и переноса фиксируют ОС каждой стороны. Для делегированной установки Debian используются собственное действие и пространство имён подписи. Старое разрешение Ubuntu не даёт прав на Debian. Профиль восстановления разрешает только прежний выпуск ОС.

**Границы проверки.** Для каждой операции отличайте поддержку в коде от [результатов испытаний](../../reviews/v2.2-acceptance.ru.md). Отдельно проверена [установка на публичном VPS](../../reviews/v2.2-provider.ru.md).

## English

**Decision for 2.2.** Eligibility depends on the individual host and operation. Ubuntu remains the default. A fresh single host can also use Debian 13 trixie on amd64. In-place distribution changes are outside this workflow.

**Compatibility.** Guided setup keeps the original `ubuntu` field for 24.04 (noble) and 26.04 (resolute). Debian uses a distinct `system` record containing the `solo-vps.system.v1` schema, distribution, version, codename and architecture. A record with both fields is invalid. Before a Stable update the executor matches the record to the live system. It never transfers old receipts or permissions. Finish pending operations with the original code.

**Worker.** The `solo-vps.worker.v1` profile still means Ubuntu 24.04 amd64. In `solo-vps.worker.v2` the OS choice is part of approval and membership. A registered node keeps its existing profile. A change of OS requires a new worker and a separate decision about application data.

**Maintenance.** Debian requires an active `trixie-security` index. First installation pins five Docker packages to exact versions from the official repository. A partial set stops installation. A full replay verifies the engine without reinstalling packages. Recovery is exercised on another machine running the same OS release and panel version. Mini and transfer plans bind the OS on each side. Debian delegation has its own action and signing namespace. An Ubuntu grant cannot authorize a Debian update. The recovery profile requires the same OS release.

**Evidence.** Check [the test record](../../reviews/v2.2-acceptance.md) for each implemented operation. The [public VPS install](../../reviews/v2.2-provider.md) is a separate exercise.

## 简体中文

**2.2 决策。** 系统支持范围由具体主机和操作决定。默认系统仍为 Ubuntu。全新单机也可选用 amd64 架构的 Debian 13 trixie。此流程不支持在运行中的主机上原地更换发行版。

**兼容性。** 向导为 Ubuntu 24.04（noble）及 26.04（resolute）保留原来的 `ubuntu` 字段。Debian 使用独立的 `system` 记录，包含格式 `solo-vps.system.v1`、发行版、版本、代号及架构。两个字段同时存在时拒绝操作。Stable 更新前，执行器核对记录和主机的实际系统，不迁移原来的回执或权限。请用原版本代码完成未结束的操作。

**工作节点。** `solo-vps.worker.v1` 仍表示 Ubuntu 24.04 amd64。`solo-vps.worker.v2` 将系统选择纳入操作批准和节点绑定。已注册节点保留原配置格式。更换系统需要准备新节点，并单独决定如何处理应用数据。

**维护。** Debian 需要启用有效的 `trixie-security` 索引。首次安装从官方仓库为五个 Docker 软件包确定精确版本。如仅装有部分软件包则停止。完整安装后的重复执行只验证引擎，不重新安装软件包。恢复测试使用另一台运行相同系统版本和相同面板版本的主机。Mini 与迁移计划分别固定各端的操作系统。Debian 委托更新使用独立的操作和签名命名空间。Ubuntu 的授权不能用于 Debian。恢复配置要求使用原系统版本。

**验证范围。** 各项功能的实测情况见[验收记录](../../reviews/v2.2-acceptance.zh.md)。[公网 VPS 安装](../../reviews/v2.2-provider.zh.md)单独验证。
