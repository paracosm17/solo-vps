# Проверка ОС в KVM · OS qualification in KVM · KVM 系统验证

**RU.** Выполняйте команды по очереди в одноразовой среде Linux amd64 с KVM. Используйте чистый коммит, вымышленные данные и отдельное сетевое пространство без доступа к рабочей инфраструктуре. Проверьте место и ОЗУ. Владелец тестовой папки и процесса QEMU должен быть обычным пользователем. Остановитесь при первой ошибке и сохраните причину до удаления ВМ.

**EN.** Run the commands in sequence on an isolated disposable amd64 Linux controller with KVM. Use a clean commit, synthetic data and a separate network namespace without access to production. Check disk and RAM. The test directory and QEMU process must belong to an unprivileged user. Stop on the first error and record it before destroying the guest.

**简体中文。** 在隔离的一次性 Linux amd64 控制器上使用 KVM，按顺序执行命令。使用干净的提交、模拟数据和无法访问生产环境的独立网络命名空间。先检查磁盘空间和内存。测试目录和 QEMU 进程应属于普通用户。遇到第一个错误时停止，记录原因后再销毁虚拟机。

## 1. Контроллер · Controller · 控制器

[Зависимости и TAP · Prerequisites and TAP · 依赖与 TAP](../../../docs/testing.md#solo-vps-test-lab) · [Парный стенд · Pair lab · 双机环境](README.md)

- **RU.** В корне проверенного Git запустите первый блок один раз. Для восстановления в TCG сразу перейдите к «Проверке восстановления без KVM» в разделе 5. TAP там не нужен. Для основного стенда KVM выполните только блок создания `svlab0` из руководства по TAP с уже заданным `SOLO_VPS_LAB_ROOT`. Для Chromium нужны системные библиотеки и `certutil`. Пакеты, образы и открытые метаданные GitHub загружаются через интернет.
- **EN.** Run this first block once at the root of the reviewed Git checkout. For TCG recovery skip TAP and go directly to “Recovery without KVM” in section 5. For the main KVM lab run only the `svlab0` creation block in the TAP guide using the existing `SOLO_VPS_LAB_ROOT`. Install Chromium's system dependencies and `certutil`. Package downloads, images and public GitHub metadata require internet access.
- **简体中文。** 在已审核的 Git 仓库根目录执行一次以下命令。使用 TCG 验证恢复时，无需 TAP，直接进入第 5 节的“无 KVM 恢复检查”。使用 KVM 主测试环境时，沿用已设置的 `SOLO_VPS_LAB_ROOT`，仅执行 TAP 指南中创建 `svlab0` 的命令。安装 Chromium 的系统依赖和 `certutil`。下载软件包、镜像及 GitHub 公开元数据需要联网。

```bash
set -euo pipefail
umask 077
df -h "$HOME"
free -h
export LAB
LAB=$(mktemp -d "$HOME/solo-p2.XXXXXXXX")
touch "$LAB/.own-lab"
export SOLO_VPS_LAB_ROOT="$LAB" SOLO_VPS_DATA_DIR="$LAB/control"
export SOLO_LAB_PAGE_REPORTING=1
export LANG=C.UTF-8 LC_ALL=C.UTF-8 PYTHONDONTWRITEBYTECODE=1
export PLAYWRIGHT_BROWSERS_PATH="$LAB/chromium"
git clone --local --no-hardlinks . "$LAB/src"
cd "$LAB/src"
python3 -m venv "$LAB/env"
export PATH="$LAB/env/bin:$PATH"
python -m pip install ansible-core==2.21.4 PyYAML playwright==1.66.0
python -m playwright install chromium --only-shell
git rev-parse HEAD
dirty=$(git status --porcelain --ignored)
test -z "$dirty"
```

## 2. Установка и измерения · Installation and measurements · 安装与测量

**RU.** Повторяйте блок для каждой ОС в той же среде. Навык собирается из локального коммита. Проверка адреса и неверного ключа сначала отказывает. Затем драйвер подставляет частные DNS и адрес, ответы GitHub о тестовом теге, локальный Git-пакет и временное доверие к тестовому центру сертификации. Реальный Chromium входит в панель. Перед проверкой скрипт прерывает установку, продолжает её через `--finish` и ожидает отказа при следующем повторе.

**EN.** Repeat the block for each OS in the same environment. The skill comes from the local commit. First verify refusal of the private address and an incorrect key. The driver then supplies private DNS and address, fixture GitHub replies for a test tag, a local Git pack and temporary trust in the test CA. Real Chromium signs in. The driver interrupts setup before verification, resumes with `--finish` and requires the next attempt to stop.

**简体中文。** 在同一环境中为每个系统重复以下步骤。使用本地提交打包安装技能。先验证私有地址和错误密钥都会被拒绝。随后驱动程序提供私有 DNS 和地址、测试标签的 GitHub 模拟响应、本地 Git 包以及对测试 CA 的临时信任。使用真实的 Chromium 登录。驱动程序在验证前中断安装，通过 `--finish` 恢复，并要求下次重复操作被拒绝。

```bash
platform_step() {
    python -Bu experiments/topology/lab/v22_agent.py "$@"
}
guest_system=24.04
test ! -e "$LAB/source-$guest_system" && test ! -L "$LAB/source-$guest_system" || exit 2
platform_step boot --system "$guest_system"
platform_step agent
platform_step replay
platform_step reboot
platform_step measure
platform_step historical
platform_step reboot
platform_step postcheck
if test "$guest_system" = 13; then
    platform_step security
    cat "$LAB/current/security-result.json"
fi
source_guest=$(cat "$LAB/current/owner")
(set -C; printf '%s\n' "$source_guest" > "$LAB/source-$guest_system")
du -sh "$LAB"
platform_step destroy
```

**RU.** Укажите в `guest_system` выпуск Ubuntu (`24.04` или `26.04`) либо Debian (`13`). Снимайте замеры после первой перезагрузки на Reviewed 4.7.10. Приложение и панель используют один образ. Шаг `historical` задаёт в тестовой обёртке ответ CDN с версией 4.7.11 и проверяет прерванное обновление. Проверки выпуска и образа требуют доступа к источникам. При ограничении запросов дождитесь его снятия и проверьте состояние операции перед продолжением.

**EN.** Set `guest_system` to the Ubuntu release (`24.04` or `26.04`) or the Debian release (`13`). Measure after the first reboot on Reviewed 4.7.10, while the application and panel use the same image. The `historical` step supplies the CDN selection 4.7.11 in the test wrapper and exercises an interrupted upgrade. Release and image verification still need upstream access. On a rate limit, wait for the reset and inspect the operation before resuming.

**简体中文。** 将 `guest_system` 设置为 Ubuntu 版本（`24.04` 或 `26.04`）或 Debian 版本（`13`）。在 Reviewed 4.7.10 第一次重启后测量，此时应用和面板使用相同的镜像。`historical` 步骤在测试包装器中指定 CDN 版本 4.7.11，验证中断升级的恢复。检查版本和镜像仍需访问上游。若触发限流，等待配额恢复，核实操作状态后再继续。

### Debian 13 amd64

Сохраните `current/security-result.json` до удаления ВМ. Для каждой новой версии требуются запись `status installed` в новых строках журнала dpkg и совпадение с доверенным индексом безопасности. В начале и конце каждого прохода служба планового обновления должна быть неактивна с той же меткой старта. Поля `dry_selection` и `announced` содержат списки из вывода программы, если она их выдала. Проверка не определяет адрес фактической загрузки.

Save `current/security-result.json` before removing the VM. Each new version must match both a fresh dpkg `status installed` entry and the trusted security index. The scheduled upgrade service must be inactive with the same start timestamp at both ends of each run. The `dry_selection` and `announced` fields record package lists when the updater prints them. This check does not identify the download location.

删除虚拟机前请保存 `current/security-result.json`。每个新版本必须同时匹配新增的 dpkg `status installed` 日志和可信安全索引。每轮开始和结束时，定时升级服务都必须处于非活动状态且启动时间戳相同。更新程序若输出软件包列表，则分别记录在 `dry_selection` 和 `announced` 中。此检查不能确定实际下载地址。

- **RU.** Для [образа Debian](https://cdimage.debian.org/images/cloud/trixie/20261217-2695/) сверяются список SHA-512 по HTTPS, закреплённая в коде сумма и файл. Отдельной проверки подписи манифеста Debian нет. Шаг `security` расшифровывает контрольную копию 4.7.11, проверяет обе службы расписания APT и правила `trixie-security`. После пробного прохода он один раз запускает `unattended-upgrade`, сверяет изменения пакетов, перезагружает ВМ и повторяет проверку платформы. Ноль изменений означает, что установка пакетов в этом проходе не подтверждена. При обрыве после записи `security-attempt` остановитесь и проверьте журнал APT. Не удаляйте отметку ради повтора.
- **EN.** For the [Debian image](https://cdimage.debian.org/images/cloud/trixie/20261217-2695/), the driver matches the HTTPS SHA-512 list, the digest pinned in the code and the file. It does not independently verify a signature on the Debian manifest. The `security` step decrypts the 4.7.11 checkpoint and checks both APT timers and the `trixie-security` policy. It then performs a dry run, runs `unattended-upgrade` once, checks package changes, reboots the VM and replays platform verification. Zero changes leave actual package installation unproven. After an interruption with `security-attempt` present, stop and inspect the APT log. Preserve the marker.
- **简体中文。** [Debian 镜像](https://cdimage.debian.org/images/cloud/trixie/20261217-2695/)需同时匹配通过 HTTPS 获取的 SHA-512 清单、代码中固定的摘要和文件校验值。此流程不会单独验证 Debian 清单签名。`security` 步骤会解密 4.7.11 检查点，核对两个 APT 定时器和 `trixie-security` 策略。模拟运行后仅执行一次 `unattended-upgrade`，核对软件包更改，重启虚拟机并重新验证平台。如果没有更改，则本次未证明安装过软件包。若写入 `security-attempt` 后中断，请保留标记，先检查 APT 日志。

### Методика · Method · 测量方法

- **RU.** После 120 секунд ожидания и десяти разогревающих запросов измеряются три пары окон по 120 секунд. В первом окне приложение без внешней нагрузки, во втором выполняется пять новых TLS-запросов в секунду за одним файлом PHP-сервера. PostgreSQL с 42 строками проверяется отдельно до и после серии. Учитывайте фоновые задачи панели и разброс трёх замеров. Результаты описывают всю ВМ в данных условиях.
- **EN.** A 120-second settling period and ten warm-up requests precede three pairs of 120-second windows. Each pair starts without external application traffic, then fetches one file from the PHP server over five new TLS connections per second. PostgreSQL with 42 rows is checked separately before and after the series. Account for background panel jobs and the spread of the three measurements. Results describe the whole guest under these conditions.
- **简体中文。** 等待 120 秒，发送 10 次预热请求，然后测量三组各两个 120 秒的窗口。每组先不发送外部应用请求，再每秒新建五次 TLS 连接，从 PHP 服务器读取同一文件。在测量前后分别检查含 42 行的 PostgreSQL 数据。解读时应考虑面板后台任务及三次测量的波动。结果仅反映这些条件下整台虚拟机的资源占用。

- **RU.** Параметры каждой ВМ составляют 4 vCPU, 3 072 МиБ ОЗУ и диск 50 ГиБ. Контроллер использует до четырёх потоков, чтобы долгий ответ не задерживал следующий запрос. Опоздание на 200 мс, ошибка ответа или незавершённое окно исключают всю серию. Предварительные результаты с другими параметрами не смешивайте с этой серией.
- **EN.** Each guest gets 4 vCPUs, 3,072 MiB of RAM and a 50 GiB disk. The controller uses up to four threads so a slow response can overlap the next request. A dispatch delay of 200 ms, a failed response or an incomplete window rejects the entire series. Keep preliminary runs with other settings separate.
- **简体中文。** 每台虚拟机分配 4 个 vCPU、3,072 MiB 内存和 50 GiB 磁盘。控制器最多使用四个线程，让较慢的响应与下一个请求并行。若发送延迟达到 200 毫秒、响应出错或窗口不完整，则整组数据无效。其他设置下的预跑数据应单独保留。

- **RU.** После всех трёх запусков сравните отчёты. Нужны один коммит, одна конфигурация виртуальных машин и нагрузки, одна версия Docker и одинаковые идентификаторы всех восьми образов по ролям. Сравнивайте медианы вместе с диапазонами.
- **EN.** Compare the reports after all three runs. Require one commit, the same VM and load configuration, the same Docker version and matching image IDs for all eight roles. Read medians alongside ranges.
- **简体中文。** 三次运行结束后比较报告。三组数据必须使用同一提交、相同的虚拟机和负载配置、同一 Docker 版本，并且八个角色的镜像 ID 逐一匹配。请同时查看中位数及取值范围。

```bash
reports=()
for version in 24.04 26.04 13; do
    source_id=$(cat "$LAB/source-$version")
    [[ "$source_id" =~ ^svlab-[0-9a-f]{16}$ ]] || exit 2
    reports+=("$LAB/results/$source_id/resources.json")
done
python -Bu experiments/topology/lab/v22_compare.py "${reports[@]}"
```

## 3. Другая машина · Replacement · 替换虚拟机

**RU.** Оставьте исходные зашифрованные копии и журнал в `LAB`. Возьмите отдельную чистую ВМ с той же ОС и тот же Git-коммит. Для восстановления исходной 4.7.10 выберите `restore`, для обновлённой 4.7.11 — `restore-stable`. Для каждой ветки нужна своя новая ВМ. Не переносите журнал управления на замену.

**EN.** Keep the encrypted source copies and evidence in `LAB`. Use a separate fresh guest of the same OS and the same commit. Choose `restore` for the original 4.7.10 or `restore-stable` for the upgraded 4.7.11. Each path requires a new guest. Keep the replacement's own control journal.

**简体中文。** 将原始加密副本和记录保存在 `LAB` 中。使用相同的操作系统和 Git 提交，在独立的新虚拟机上恢复。原始 4.7.10 选择 `restore`，升级后的 4.7.11 选择 `restore-stable`。每条路径都要使用新的虚拟机。替换虚拟机保留自己的管理日志。

**RU.** Для дополнительной проверки обновления восстановленной панели задайте `followup=4.7.13` перед этим блоком. После `restore-stable` и перезагрузки стенд сверяет SHA-256 расшифрованного архива 4.7.11 с записью `test-postcheck`. Версию задаёт тестовый ответ CDN. Проверяются реальный коммит, digest и отсутствие добавленных файлов миграций в исходниках. После записи `followup-attempt` повторная попытка запрещена. При обрыве сохраните результаты и разберите состояние ВМ отдельно. Файл `results/<guest>/followup.json` содержит SHA-256 архива и начальной части `lab.jsonl` до записи результата обновления, идентификатор плана и результаты проверок до и после перезагрузки. Этот шаг не создаёт копию 4.7.13.

**EN.** To check one more upgrade on the recovered panel, set `followup=4.7.13` before this block. After `restore-stable` and reboot, the lab matches the SHA-256 of the decrypted 4.7.11 archive to the `test-postcheck` record. A simulated CDN reply selects the historical version. The lab verifies the real commit, digest and zero added migration files in the upstream source. A recorded `followup-attempt` blocks retries. On interruption, preserve the results and inspect the guest separately. The `results/<guest>/followup.json` receipt records the archive digest, the digest of the `lab.jsonl` prefix before the final upgrade entry, the plan ID and checks before and after reboot. This step does not create a 4.7.13 backup.

**简体中文。** 如需在已恢复的面板上再验证一次升级，请在本段命令前设置 `followup=4.7.13`。完成 `restore-stable` 和重启后，程序会将解密后的 4.7.11 备份 SHA-256 与 `test-postcheck` 记录核对。模拟 CDN 响应只选择历史版本。程序会核对真实提交、镜像摘要并确保上游源码没有新增迁移文件。写入 `followup-attempt` 后禁止重试。若发生中断，请保留结果并单独检查虚拟机。`results/<guest>/followup.json` 中记录备份摘要、写入升级结果之前的 `lab.jsonl` 前缀摘要和计划 ID及重启前后的检查结果。此步骤不会生成 4.7.13 的备份。

```bash
recovery_step=restore-stable
source_guest=$(cat "$LAB/source-$guest_system")
platform_step boot --system "$guest_system"
platform_step "$recovery_step" --source-guest "$source_guest"
platform_step replay
platform_step reboot
if test "$recovery_step" = restore-stable; then
    platform_step postcheck
    if test "${followup:-}" = 4.7.13; then
        python -Bu -m experiments.topology.lab.v22_followup || exit 2
    fi
else
    platform_step replay
fi
platform_step destroy
```

## 4. Замена рабочего узла · Worker replacement · 替换工作节点

- **RU.** Сначала удалите одиночную ВМ. Для пары нужны свободные локальные порты 28220, 28221, 28440 и 28441, место для двух дисков и запас ОЗУ сверх 4 608 МиБ. Панель на Ubuntu 26.04 обновляется с 4.7.10 до 4.7.13 через 4.7.11. За ней подключается чистый worker на Ubuntu 24.04 с прежним профилем v1. В этой паре `edge` означает рабочий узел. Никогда не запускайте эти шаги на шлюзе.
- **EN.** Destroy the single guest first. Reserve local ports 28220, 28221, 28440 and 28441, two disks and memory headroom above 4,608 MiB. Upgrade the Ubuntu 26.04 panel from 4.7.10 through 4.7.11 to 4.7.13. Then enroll a clean Ubuntu 24.04 worker with the original v1 profile. In this pair `edge` is the worker. Never use these steps on a gateway.
- **简体中文。** 先销毁单机测试虚拟机。预留本地端口 28220、28221、28440 和 28441、两块磁盘的空间以及超过 4,608 MiB 的额外内存余量。将 Ubuntu 26.04 上的面板从 4.7.10 经 4.7.11 升级到 4.7.13，再用原来的 v1 配置注册一台全新的 Ubuntu 24.04 工作节点。在这组测试中 `edge` 表示工作节点。禁止在网关上执行。

```bash
cd "$LAB/src/experiments/topology/lab"
export SOLO_LAB_SMALL_PAIR=1 ANSIBLE_PLAYBOOK="$LAB/env/bin/ansible-playbook"
python -Bu v22_pair.py boot panel patch11 patch13
python -Bu nodes_pair.py copy note outage strict
python -Bu v22_pair.py original
python -Bu v13_worker.py prepare
python -Bu v13_fault.py interstage harden
python -Bu v13_network.py keys login active source volume publication
python -Bu v13_fault.py override before after ack
python -Bu v13_accept.py legacy worker workload
python -Bu v13_accept.py copy refresh drain
```

- **RU.** Сверьте результаты приложения, панели и копии по [сценарию worker](NODES.md). Дождитесь истечения допуска регистрации и подтвердите отсутствие прежней записи и приложения в панели. Следующий блок удаляет остатки тестовой нагрузки и уничтожает старую ВМ после вывода из эксплуатации. Замена получает новое имя, ключи и профиль v2 для Ubuntu 26.04. На обеих машинах проверяется отказ при неверной ОС до выдачи разрешения на запись.
- **EN.** Check the application, panel and backup results against the [worker exercise](NODES.md). Wait for the enrollment window to expire and confirm that the old registration and application are absent in the panel. The next block removes residual test workloads and destroys the retired guest. The replacement uses a distinct name, new keys and a v2 profile for Ubuntu 26.04. Both workers must refuse an OS mismatch before acquiring a write reservation.
- **简体中文。** 按照[工作节点验证流程](NODES.md)核对应用、面板和备份结果。等待注册授权过期，并确认面板中已无原注册记录及应用。下一组命令会清理剩余测试负载并销毁已退役的虚拟机。新主机采用独立名称、新密钥和适用于 Ubuntu 26.04 的 v2 配置。两台工作节点都应在取得写入预留之前拒绝不匹配的操作系统。

```bash
python -Bu v13_accept.py refresh absent finish-drain
python -Bu v13_worker.py reboot retire
python -Bu v13_network.py denied
python -Bu v22_pair.py replace replacement
python -Bu v13_worker.py prepare
python -Bu v13_fault.py interstage harden
python -Bu v13_network.py keys login active source volume publication
python -Bu v13_fault.py override before after ack
python -Bu v13_accept.py stale legacy replacement workload
python -Bu pair.py destroy
cd "$LAB/src"
```

Команда `v22_pair.py replace` сама перезагружает выведенную ВМ. До и после перезагрузки она требует `RETIRED`, архивную запись без активной регистрации, отсутствие контейнеров и томов. Для проверки UUID панели нужен действующий токен от `refresh`. При истечении срока проверка останавливается без выдачи нового токена.

`v22_pair.py replace` reboots the retired guest. Before and after reboot it requires `RETIRED`, an archived receipt with no active enrollment, and no containers or volumes. Checking the panel UUID uses the existing token from `refresh`. If it expires, the check stops without issuing a new token.

`v22_pair.py replace` 会重启已退役的虚拟机。重启前后均须确认状态为 `RETIRED`、注册记录已归档且没有活动注册、容器或卷。面板 UUID 的检查使用 `refresh` 已签发的令牌。令牌过期时停止检查，不会自动签发新令牌。

Для проверки вывода узла 26.04 из эксплуатации повторите раздел 4 **на новой паре в отдельном каталоге стенда**. Во всех трёх командах с `v22_pair.py` поставьте `--resolute-first` сразу после имени файла. Тогда первым будет профиль v2 на Ubuntu 26.04, а его заменой станет v1 на чистой Ubuntu 24.04. Версия ОС панели не меняется.

To test retiring the 26.04 worker, repeat section 4 **on a fresh pair in a separate lab directory**. Insert `--resolute-first` immediately after `v22_pair.py` in all three invocations. This uses a v2 worker on Ubuntu 26.04 first and replaces it with a fresh v1 worker on Ubuntu 24.04. The panel OS stays the same.

要验证 26.04 工作节点退役，请在**独立实验目录中的全新虚拟机对**上重复第 4 节。在三条涉及 `v22_pair.py` 的命令中，均紧接文件名加上 `--resolute-first`。先在 Ubuntu 26.04 使用 v2 配置，然后替换为使用 v1 配置的全新 Ubuntu 24.04 工作节点。面板的操作系统保持不变。

### Debian 13 · worker + PostgreSQL

**RU** · На отдельной чистой паре добавьте `--debian` сразу после `v22_pair.py` во всех трёх командах раздела 4. Тогда панель и оба последовательных worker используют Debian 13. Для переноса остановитесь перед `pair.py destroy`. В этом же сеансе задайте `export V14_SET=trixie` и выполните [перенос приложения](MOVE.md) на этой паре. Сохраните профиль вместе с архивом. Если у панели хранилище containerd, а у worker классическое, сверяйте и локальные идентификаторы, и общий дайджест конфигурации для каждого образа. После проверки удалите только свою пару.

**EN** · On a separate clean pair add `--debian` immediately after `v22_pair.py` in all three commands in section 4. The panel and both successive workers use Debian 13. For a transfer, stop before `pair.py destroy`, set `export V14_SET=trixie` in that shell and run the [application transfer](MOVE.md) on this pair. Keep the profile with the archive. With containerd on the panel and the classic store on the worker, verify both local IDs and the shared configuration digest for each image. Remove only this pair after verification.

**简体中文** · 在单独的全新虚拟机对上，在第 4 节的三条命令中紧接 `v22_pair.py` 添加 `--debian`。面板和先后两台工作节点都将使用 Debian 13。若要验证迁移，请在 `pair.py destroy` 之前停下，在同一个终端设置 `export V14_SET=trixie`，然后用这对虚拟机执行[应用迁移](MOVE.md)。将配置与归档一起保存。当面板使用 containerd、工作节点使用传统存储时，逐个核对两个本地镜像 ID 及共同的配置摘要。验证后只销毁本次虚拟机对。

## 5. Debian 13 · Делегирование и восстановление · Delegation and recovery · 委托与恢复

**RU** · Запускайте в отдельной среде из раздела 1, с поддержкой снимков qcow2, `age`, Restic и достаточным местом для восстановления. Имя `prod` означает одноразовую ВМ. Только на ней после проверки копии драйвер ставит исторический `unzip` 6.0-29 из подписанного снимка Debian 13.1. Нужна доступная версия `6.0-29+deb13u1` из `trixie-security`. При изменении архива или кандидата остановитесь. Не переносите этот шаг на рабочие системы.

**EN** · Start in a separate environment from section 1 with qcow2 overlays, `age`, Restic and room for restoration. The name `prod` denotes a disposable VM. Only after a backup rehearsal there does the fixture install historical `unzip` 6.0-29 from the signed Debian 13.1 snapshot. It requires the `trixie-security` candidate `6.0-29+deb13u1`. Stop if the snapshot or candidate changes. Never run this fixture on a real installation.

**简体中文** · 在第 1 节的独立环境中准备 qcow2 覆盖层、`age`、Restic 和足够的恢复空间。`prod` 只代表一次性虚拟机。测试程序先验证备份，然后仅在该虚拟机上安装来自已签名 Debian 13.1 快照的历史版本 `unzip` 6.0-29。要求 `trixie-security` 中的候选版本为 `6.0-29+deb13u1`。快照或版本改变时应停止，禁止在实际系统上运行该测试。

```bash
cd "$LAB/src/experiments/topology/lab"
export SOLO_LAB_SMALL_PAIR=1 ANSIBLE_PLAYBOOK="$LAB/env/bin/ansible-playbook"
df -h "$LAB"
du -sh "$LAB"
python -Bu v22_policy.py initial stage fixture
python -Bu v17_agent.py install
```

**RU** · Продолжите с раздела [Lose an answer](DELEGATION.md#lose-an-answer), затем выполните обычный сценарий с отзывом доступа. Шесть проверок используют отдельные диски поверх остановленного гостя. При неизвестном результате установщика требуйте сверки без повторного запуска. Проверьте удаление обоих разрешений sudo. Остановите гостя после проверок либо оставьте его для следующего раздела.

**EN** · Continue at [Lose an answer](DELEGATION.md#lose-an-answer), then run the ordinary path including withdrawal. The six exercises use separate overlays of the stopped guest. An unknown installer result requires reconciliation without another invocation. Confirm withdrawal of both sudo permissions. Retire this guest when done or keep it for the next section.

**简体中文** · 从 [Lose an answer](DELEGATION.md#lose-an-answer) 开始，随后执行包含撤权的正常流程。六次实验分别在已关机虚拟机的独立覆盖层上进行。安装结果未知时应核对状态，禁止再次运行安装器。确认两项 sudo 权限已撤销。结束后销毁此虚拟机，或留给下一节使用。

### Отдельная машина · Independent replacement · 独立替换主机

**RU** · Перед захватом потребуется успешная проверка исходных приложений и отсутствие незавершённых операций. Этап `claim` проверяет потерю обработчика с двух сторон записи брони и новый допуск после перезагрузки. Сравните результаты с [проверкой восстановления](REBUILD.md). До отдельной проверки копии вне ВМ исходную ВМ сохраняйте.

**EN** · First verify the original applications and rule out any pending operation. The `claim` step interrupts the handler on either side of the reservation write and checks fresh approval after reboot. Compare results with the [recovery rehearsal](REBUILD.md). Keep the source guest until the off-guest backup has been independently verified.

**简体中文** · 先验证原应用正常且没有待处理的操作。`claim` 在预留记录写入前后分别中断处理程序，并在重启后验证重新授权。按[恢复演练](REBUILD.md)核对结果。在完成虚拟机外备份的独立验证前保留源虚拟机。

```bash
python -Bu v16_pair.py code build retire admin seed configure before preview
python -Bu v16_copy.py early claim reboot capture external verify
```

**RU** · Только после сверки полного ID снимка, чтения и пробного восстановления в этом одноразовом стенде выполните отдельно `python -Bu v16_copy.py lose` из [процедуры утилизации](REBUILD.md#retire-exactly-this-disposable-source). Для Debian вместо создания исторического пакета и команды `new` выполните `python -Bu v16_target.py new-current preload branch code`. Систему выбирает проверенный архив. Цель остаётся в карантине, без перенаправления публичного трафика.

**EN** · Only after checking the full snapshot ID, readback and rehearsal in this disposable lab, run `python -Bu v16_copy.py lose` separately as described in the [retirement procedure](REBUILD.md#retire-exactly-this-disposable-source). For Debian use `python -Bu v16_target.py new-current preload branch code` in place of building the historical bundle and running `new`. The verified archive determines the OS. Keep the target quarantined without forwarding public traffic.

**简体中文** · 仅在此一次性环境中核对完整快照 ID、回读结果并完成试恢复后，按照[销毁步骤](REBUILD.md#retire-exactly-this-disposable-source)单独运行 `python -Bu v16_copy.py lose`。Debian 使用 `python -Bu v16_target.py new-current preload branch code` 代替创建历史版本包和运行 `new`。从已验证的归档确定操作系统。目标主机保持隔离，不转发公网流量。

**RU** · Проверьте оба образа Sentinel на независимых парах. На первом источнике выполните `v16_pair.py code sensor build retire admin seed configure before preview`, требуйте 1.1.5. На пустой замене после `new-current preload branch code` используйте `observed mismatch` для отказа с 1.1.10. Начните штатные проверки с `blank code retag isolate uncertain` на свежем слое. На втором источнике вставьте `observed` после `code` и до `build`. На второй цели выполните `new-current preload code mismatch observed branch code`. Сначала подтвердите отказ 1.1.5, затем совпадение 1.1.10. Продолжайте с `retag isolate uncertain`. В обоих случаях смените прерванный слой согласно инструкции и завершите через `finish`. Если Coolify уже успел заменить контейнер, остановитесь и сверьте `sensor`. Пропущенный отрицательный тест не засчитывайте.

**EN** · Exercise both Sentinel images on independent pairs. On the first source run `v16_pair.py code sensor build retire admin seed configure before preview` and require 1.1.5. On the empty replacement after `new-current preload branch code`, run `observed mismatch` to check refusal on 1.1.10. Start the regular checks with `blank code retag isolate uncertain` on a fresh overlay. On the second source insert `observed` after `code` and before `build`. On the second replacement use `new-current preload code mismatch observed branch code`. Confirm rejection on 1.1.5 and then a matching 1.1.10. Continue with `retag isolate uncertain`. In both cases discard the interrupted overlay as documented and complete the `finish` step. If Coolify has already replaced a container, stop and check `sensor`. A skipped negative test does not count.

**简体中文** · 使用两组独立虚拟机验证两个 Sentinel 镜像。第一台源机运行 `v16_pair.py code sensor build retire admin seed configure before preview`，确认版本为 1.1.5。空白目标机执行 `new-current preload branch code` 后运行 `observed mismatch`，确认 1.1.10 被拒绝。换用新覆盖层，从 `blank code retag isolate uncertain` 开始常规检查。第二台源机在 `code` 后、`build` 前插入 `observed`。第二台目标机执行 `new-current preload code mismatch observed branch code`，先确认拒绝 1.1.5，再核对 1.1.10 一致。继续执行 `retag isolate uncertain`。两次都要按说明丢弃中断的覆盖层并完成 `finish`。若 Coolify 已替换容器，请停止并检查 `sensor`。跳过的负面测试不能算作通过。

### Проверка восстановления без KVM · Recovery without KVM · 无 KVM 恢复检查

**RU** · Только для функциональной проверки на отдельном контроллере с закрытой сетью и чистым `$LAB` из первого блока раздела 1, без `svlab0`. В этом режиме работает одна ВМ с ролью `prod`, 4 vCPU и 3072 МиБ RAM. После каждого запуска сверяйте `BOOT prod QEMU/TCG`. Эмулятор не подходит для замеров ресурсов, испытаний нескольких узлов и подтверждения KVM. Ожидание метки загрузки увеличено до 30 минут. При ошибке остановитесь. Команда `lose` ниже удаляет одноразовый диск и каталог операции. До неё проверьте три импорта и обе суммы. Сохраните весь `$LAB/rescue` до завершения испытания.

**EN** · For functional tests only. Use a separate controller, an isolated network and an empty `$LAB` from the first block of section 1. Skip `svlab0`. This mode runs one `prod` guest with 4 vCPUs and 3,072 MiB RAM. Check for `BOOT prod QEMU/TCG` after each start. Exclude these runs from resource comparisons, multi-node tests and KVM evidence. The serial boot marker may take up to 30 minutes. Stop on any error. The `lose` command below deletes the disposable disk and operation workspace. Check the three imports and both digests first. Keep the entire `$LAB/rescue` directory until the exercise ends.

**简体中文** · 仅用于功能检查。只运行第 1 节的第一段命令，准备独立控制端、隔离网络和空的 `$LAB`，不创建 `svlab0`。此模式一次只运行一台 `prod` 虚拟机，配置 4 个 vCPU 和 3072 MiB 内存。每次启动后核对 `BOOT prod QEMU/TCG`。此类结果不用于资源对比、多节点测试或 KVM 验证。串口启动标记最长等待 30 分钟。失败时立即停止。下方的 `lose` 会删除一次性磁盘和操作工作目录，先确认三个数据库的导入结果及两项校验和。保留完整的 `$LAB/rescue` 目录直到试验结束。

```bash
set -euo pipefail
cd "$LAB/src/experiments/topology/lab"
export SOLO_LAB_SMALL_PAIR=1 SOLO_LAB_TCG=1
df -h "$LAB"
free -h
python -Bu v22_policy.py initial
python -Bu v16_pair.py code sensor build retire admin seed configure before preview
python -Bu v16_copy.py capture external verify
```

**RU** · Только после успешной сверки. Готовьте замену с тем же профилем Sentinel. Проверяйте изоляцию и обе записи. При потере ответа до повтора посмотрите статус и данные каждого сервиса. Для испытания обрывов используйте [отдельный порядок](REBUILD.md).

**EN** · Proceed only after verification. Use the same Sentinel profile on the replacement. Check isolation and both writes. If a reply is lost, inspect status and both services' data before retrying. Follow the [separate procedure](REBUILD.md) for interruption tests.

**简体中文** · 核验成功后才能继续。替换机使用相同的 Sentinel 配置。检查隔离状态和两次写入。如果响应丢失，先查看状态和两个服务的数据，再决定是否重试。中断测试按[独立流程](REBUILD.md)进行。

```bash
python -Bu v16_copy.py lose
python -Bu v16_target.py new-current preload code
python -Bu v16_pair.py sensor
python -Bu v16_target.py isolate
python -Bu v16_target.py finish
```

## 6. Уборка · Cleanup · 清理

- **RU** · Для восстановления в TCG после успеха, сбоя или отмены остановите только свою ВМ из `$LAB/prod/current` командой `python -Bu pair.py destroy` в каталоге драйвера. Проверьте остановку QEMU и освобождение портов 28220 и 28440 на loopback [по инструкции](REBUILD.md#cleanup). Сохраните нужные результаты и удалите только свой временный каталог. Предел 30 минут относится к первой загрузке. Сроки последующих перезагрузок и остановки прежние.
- **EN** · For TCG recovery, after success, failure or cancellation run `python -Bu pair.py destroy` in the driver directory to stop the owned guest under `$LAB/prod/current`. [Confirm](REBUILD.md#cleanup) QEMU stopped and loopback ports 28220 and 28440 are free. Save the required results and remove only your temporary directory. The 30-minute limit applies to first boot. Reboot and shutdown timeouts are unchanged.
- **简体中文** · 对于 TCG 恢复测试，无论成功、失败还是取消，都在驱动程序目录下执行 `python -Bu pair.py destroy`，仅关闭自己在 `$LAB/prod/current` 下的虚拟机。[确认](REBUILD.md#cleanup) QEMU 已退出且回环端口 28220 和 28440 已释放。保留必要结果，仅清除自己的临时目录。30 分钟上限只适用于首次启动，重启和关机时限不变。

### Основной стенд KVM · Main KVM lab · KVM 主测试环境

- **RU.** Сверьте `results/*/lab.jsonl`, `resources.json` и контрольные суммы копий. Закройте свою ВМ через `platform_step destroy`. Для отдельного стенда worker используйте его [порядок удаления](README.md). После остановки всех гостей сверьте индекс и имя TAP по [инструкции](../../../docs/testing.md#solo-vps-test-lab), удалите только свой интерфейс. Сохраните обезличенные итоги, удалите собственные временные файлы и тестовые ключи. Проверьте место повторно.
- **EN.** Verify `results/*/lab.jsonl`, `resources.json` and the backup checksums. Stop your VM with `platform_step destroy`. Use the [pair cleanup procedure](README.md) for the separate worker lab. With all guests stopped, verify the TAP index and alias in the [guide](../../../docs/testing.md#solo-vps-test-lab) and remove only your interface. Keep sanitized results and delete your own temporary files and test keys. Recheck disk usage.
- **简体中文。** 核对 `results/*/lab.jsonl`、`resources.json` 和备份校验和。通过 `platform_step destroy` 停止自己的虚拟机。独立的 worker 环境使用[双机清理步骤](README.md)。所有虚拟机停止后按[指南](../../../docs/testing.md#solo-vps-test-lab)检查 TAP 的索引和别名，仅删除自己的接口。保留脱敏结果，清理自己的临时文件和测试密钥。再次检查磁盘空间。
