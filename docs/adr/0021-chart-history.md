# ADR-0021: История CPU и RAM · CPU and RAM history · CPU 和内存历史

Status: Accepted

## Русский

**Решение принято для 2.1.** Обычный одиночный сервер использует уже установленный Sentinel. До регистрации первого владельца при штатных настройках включаем локальную историю раз в 10 секунд за 7 дней. Выбор существующего владельца сохраняем. Запросить историю и проверить её копию можно независимо.

**Зачем отдельная карточка.** Для одного ряда CPU и RAM на другой машине не требуется управление приложениями. Датчик читает только агрегаты Linux, сам отправляет данные по HTTPS и не открывает порт. На сервере панели создаём проект с одним сервисом. Владелец получает карточку, ссылку с отдельным паролем и краткий график в Logs. Участники с доступом к журналу сервиса могут видеть этот график.

**Границы доступа.** Владелец хранит комплект и выдаёт каждой стороне один файл. Приём данных требует отдельной подписи. Браузер получает доступ только к чтению. Получатель хранит хеш пароля и один ключ доставки, процесс датчика получает ключ через systemd. До создания сервиса сохраняем намерение. При потере ответа сверяем единственный результат по квитанциям и фактическим параметрам. Новый план допускает фиксацию уже созданного ресурса или изоляцию подтверждённого пустого места. Не повторяем отправку автоматически.

**Копирование.** Один хост с доступом к хранилищу сохраняет в одном снимке основные файлы, выбранные таблицы Sentinel и проверенные ряды зарегистрированных датчиков. Эти ряды читаются последовательно. Файлы живой SQLite и очередь на датчике в новый профиль не входят. При пропуске ряда сохраняем основную копию, явно сообщаем об ошибке и блокируем управляемую ротацию до подтверждения полной копии. Восстановление пишет в отдельный пустой каталог.

**Следствия.** Изменение состава панели требует пересмотра внешнего наблюдения. Единый момент съёма для разных машин, автоматическая выдача DNS или хранилища и восстановление сервиса из ряда точек не гарантируются. [Порядок работы](../charts.ru.md) · [Проверки](../../reviews/v2.1-acceptance.ru.md)

## English

**Accepted for 2.1.** The ordinary single host uses its existing Sentinel. Before the first owner registers, enable local history with the stock 10-second interval and 7-day retention. Preserve an existing owner's choices. History and archive verification are independent checks.

**Why a dedicated card.** Collecting CPU and RAM from another machine requires no application control. A sensor reads Linux aggregates and sends them over outbound HTTPS with no listener. On the panel host, create a project with one service. The owner gets a starred card, a link protected with a dedicated password and a brief trend in Logs. People with access to the service logs can see that trend.

**Access.** The owner keeps the kit and supplies each side one file. Ingestion requires a separate signature. Browser access is read-only. The receiver holds a password digest and one delivery key. The sensor receives its key through systemd. Persist intent before creating the service. After a lost reply, reconcile the one outcome against receipts and actual settings. A new plan can record the existing service or isolate a confirmed unused installation. Never resubmit creation automatically.

**Backup.** One host with storage access takes a single snapshot of core files, selected Sentinel tables and verified series from registered sensors. These series are read sequentially. The new profile excludes live SQLite files and the sensor's pending queue. A missing series still allows a core snapshot, raises an explicit failure and blocks managed rotation until a complete snapshot is confirmed. Restore into a separate empty directory.

**Consequences.** A change in panel inventory calls for external observer review. There is no common sampling instant across machines, automatic DNS or storage provisioning, or service recovery from samples alone. [Guide](../charts.md) · [Evidence](../../reviews/v2.1-acceptance.md)

## 简体中文

**2.1 已采纳。** 普通单机使用已有 Sentinel。在首位所有者注册前，采用默认的 10 秒间隔和 7 天保留期启用本地历史，保留现有所有者的选择。历史记录和归档可分别核验。

**为何使用独立卡片。** 采集另一台机器的 CPU 和内存不需要应用管理权限。传感器读取 Linux 汇总数据，通过出站 HTTPS 发送，不开启监听端口。在面板主机上创建仅包含一个服务的项目。所有者可使用置顶卡片、受独立密码保护的链接和 Logs 中的简要趋势。能访问服务日志的成员也能看到趋势。

**访问边界。** 所有者保存配对文件并为两端各提供一个文件。写入需要单独验签，浏览器只读。接收端保留密码摘要和一个传输密钥，传感器通过 systemd 获取密钥。创建服务前保存操作意图。若响应丢失，按回执和实际参数核对唯一结果。新计划可补齐现有资源的回执，或隔离确认未使用的安装目录。不得自动重复创建。

**备份。** 一台有存储权限的主机在同一快照中保存核心文件、指定 Sentinel 表和已注册传感器的已核验序列。各序列依次读取。新配置排除正在使用的 SQLite 文件和传感器待发送队列。若缺少某个序列，仍保存核心快照，明确报错并阻止受管轮换，直至确认完整快照。恢复仅写入独立空目录。

**影响。** 面板资源清单变化时需要重新核验外部观测。不同机器的采样时间并不统一。系统不会自动开通 DNS 或存储，也无法仅凭采样重建服务。[指南](../charts.zh.md) · [核验](../../reviews/v2.1-acceptance.zh.md)
