# Solo VPS 2.1 · Стенд графиков · Chart lab · 图表实验环境

**Только одноразовые ВМ.** Здесь `prod` означает тестовую панель на локальном KVM, `edge` означает вторую гостевую машину без Docker. Перед началом прочтите [подготовку](README.md). Используйте новый приватный каталог для каждого опыта и отдельное сетевое пространство без публикации портов. Остановитесь до `pair.py boot`. Команды `pair.py single` и `edge.py` здесь не нужны. На контроллере требуются Python с PyYAML, доступ к KVM, пакеты для облачных образов из README, Bash, curl с SigV4, OpenSSL и age. Запускайте тесты без `-O`.

**Disposable guests only.** Here `prod` is a local KVM test panel and `edge` is a second guest without Docker. Start with the [lab prerequisites](README.md). Use a fresh private directory for each trial and a dedicated network namespace with no published ports. Stop before `pair.py boot`. Skip `pair.py single` and `edge.py`. Provide Python with PyYAML, KVM access, the cloud image tools in the README, Bash, curl with SigV4, OpenSSL and age. Keep Python assertions enabled.

**仅限一次性虚拟机。** 此处 `prod` 为本地 KVM 测试面板，`edge` 为另一台无 Docker 的虚拟机。请先阅读[环境准备](README.md)。每次测试使用全新的私有目录和独立网络命名空间，不发布端口。在 `pair.py boot` 之前停下，跳过 `pair.py single` 和 `edge.py`。控制端须有 Python 和 PyYAML、KVM 权限、README 列出的云镜像工具、Bash、支持 SigV4 的 curl、OpenSSL 和 age。测试时启用 Python 断言。

## 1 · KVM

Убедитесь, что `LAB` и `LAB/src` указывают на свой стенд с `.own-lab` и чистую проверенную ревизию. Сверьте объём свободного места и память. Для второго прогона замените `24.04` на `26.04`, `boot26` на `boot`. Мастер настраивает только панель. Приватный центр сертификации и локальное разрешение адресов подменяют внешний DNS и ACME. Клиент владельца использует порт QEMU на loopback, исходное имя и проверку сертификата.

Confirm `LAB` and `LAB/src` are your dedicated lab marked with `.own-lab` and a clean verified revision. Check free space and memory. For the reverse run change `24.04` to `26.04` and `boot26` to `boot`. Guided setup is for the panel only. A private CA and local resolution stand in for public DNS and ACME. The owner client connects through QEMU loopback forwarding with the original hostname and certificate verification.

确认 `LAB` 和 `LAB/src` 指向带 `.own-lab` 标记的专用环境和已核验的干净版本。检查磁盘和内存。反向测试时，将 `24.04` 改为 `26.04`、`boot26` 改为 `boot`。仅面板运行向导。私有 CA 和本地解析代替公共 DNS 与 ACME。所有者客户端经由 QEMU 回环端口转发访问，保留原域名和证书校验。

```bash
set -euo pipefail
umask 077
test -f "${LAB:?}/.own-lab"
cd "$LAB/src/experiments/topology/lab"
dirty=$(git status --porcelain)
test -z "$dirty"
test ! -e "$LAB/candidate.bundle"
test ! -L "$LAB/candidate.bundle"
git bundle create "$LAB/candidate.bundle" HEAD
python3 -Bu -c "import v21_charts as q; q.guided('24.04', 'candidate')"
python3 -Bu v21_charts.py boot26 prepare source
```

Выберите одну ветвь. Обычная установка создаёт сервис и повторяет одобренные команды. Вторая останавливает тестовый процесс до вызова Coolify и затем сразу после успешного вызова с новой парой. Драйвер проверяет отказы при прежнем разрешении и сохранение полного ID, времени запуска и счётчика перезапусков. Не запускайте повторно ветвь на том же диске.

Choose one branch. The normal path creates the service and repeats the approved commands. The second path stops the test handler before calling Coolify and then, with a new pair, immediately after a successful call. It checks refusal of obsolete approvals and compares the full ID, start time and restart count. Never replay a branch on the same disk.

选择一个分支。正常流程创建服务并重复已批准的命令。另一流程先在调用 Coolify 前终止测试处理进程，再用新配对于调用成功后立即终止。检查旧批准被拒以及完整 ID、启动时间和重启计数不变。请勿在同一磁盘重复分支。

**A**

```bash
python3 -Bu v21_charts.py pair viewer
```

**B**

```bash
python3 -Bu v21_fault.py hold
python3 -Bu v21_charts.py pair
python3 -Bu v21_fault.py lost
```

**После A или B**

**After A or B**

**完成 A 或 B 后**

```bash
python3 -Bu v21_charts.py sensor verify owner cards reboot
```

### Debian 13 amd64 · 2.2

**RU** · Для свежей пары Debian 13 вместо создания `candidate.bundle` и первых двух команд Python выполните блок ниже. Мастер получает один проверенный коммит без загрузки релиза. Дайте ВМ 3 072 и 1 536 МиБ, оставьте контроллеру запас памяти. Продолжайте с `v21_charts.py pair viewer`. Для этого опыта в разделе 3 замените `before` на `before13`.

**EN** · For a fresh Debian 13 pair use this block in place of creating `candidate.bundle` and running the first two Python commands. The wizard uses one verified commit without downloading a release. Allow 3,072 and 1,536 MiB for the guests plus controller headroom. Continue at `v21_charts.py pair viewer`. In section 3 replace `before` with `before13` for this exercise.

**简体中文** · 对全新的 Debian 13 虚拟机对，请用以下命令代替创建 `candidate.bundle` 和前两条 Python 命令。向导使用已核验的单个提交，无需下载发布包。两台虚拟机分别需要 3,072 和 1,536 MiB 内存，还需为控制端预留空间。随后从 `v21_charts.py pair viewer` 继续。第 3 节中请将 `before` 换为 `before13`。

```bash
export SOLO_LAB_SMALL_PAIR=1
python3 -Bu -c "import v21_charts as q; q.guided('13')"
python3 -Bu v21_charts.py boot13 prepare source
```

## 2 · Restic + RustFS

Отдельно запустите одноразовый RustFS в той же изолированной сети на `127.0.0.1:19900`. Проверенный образ указан ниже. В примере демон работает с отдельным новым каталогом данных, общим loopback с контроллером и тестовыми файлами, доступными только его пользователю. Не передавайте ему корень стенда или Docker socket. Не выводите ключи и не используйте внешние данные.

Run a disposable RustFS instance on `127.0.0.1:19900` in the same isolated namespace. The tested image is listed below. Use a new dedicated data directory, shared controller loopback and test files private to the service account. Never expose the lab root or Docker socket to this process. Keep keys out of output and use synthetic data only.

在同一隔离网络命名空间的 `127.0.0.1:19900` 启动一次性 RustFS。下方列出已测试镜像。使用独立的新数据目录、与控制端共享的回环接口和仅限服务账户访问的测试文件。不要向该进程提供实验目录根路径或 Docker 套接字。不得输出密钥，只能使用合成数据。

```bash
mkdir -m 700 "$LAB/chart-s3"
(
  cd "$LAB/chart-s3"
  mkdir -m 700 tls
  openssl rand -hex 9 >access
  openssl rand -hex 24 >secret
  openssl rand -hex 24 >password
  openssl req -x509 -newkey rsa:2048 -nodes -days 2 -subj /CN=vault.solo.test \
    -addext "subjectAltName=DNS:vault.solo.test" -addext "basicConstraints=critical,CA:TRUE" \
    -keyout tls/rustfs_key.pem -out tls/rustfs_cert.pem
)
```

`rustfs/rustfs@sha256:2b7ab5b97481d4670de29826b09999ec809ad94e1825cec39642023477742620`

Смонтируйте или скопируйте только `access`, `secret` и `tls` в закрытый `/tmp/chart-s3` процесса RustFS. Выделите ему пустой `/data`. Пароль Restic остаётся на контроллере до передачи гостю. Внутри одноразового контейнера используйте следующую команду.

Mount or copy only `access`, `secret` and `tls` into the RustFS process's private `/tmp/chart-s3`. Provide an empty `/data`. Keep the Restic password on the controller until guest provisioning. Inside the disposable container use the following command.

只将 `access`、`secret` 和 `tls` 挂载或复制到 RustFS 进程私有的 `/tmp/chart-s3`。提供空的 `/data`。在配置虚拟机前，Restic 密码保留在控制端。在一次性容器中使用以下命令。

```bash
RUSTFS_CONSOLE_ENABLE=false /usr/bin/rustfs server --region us-east-1 \
  --address 127.0.0.1:19900 --tls-path /tmp/chart-s3/tls \
  --access-key-file /tmp/chart-s3/access --secret-key-file /tmp/chart-s3/secret /data
```

На контроллере выполните следующее один раз. Для нового гостя используется новый бакет. Шаг `timer` временно меняет только расписание в `/run` гостя. Шаг `partial` имитирует ошибку экспорта в памяти тестового процесса. Попытку удаления перехватывает тестовый исполнитель. При ошибке сначала проверьте фактическое состояние, не повторяйте инициализацию.

Run the following once from the controller. Each guest uses a new bucket. The `timer` step changes only a temporary schedule under the guest’s `/run`. The `partial` step injects an export error in the test process. Its test runner intercepts any attempt to delete snapshots. Inspect actual state after failure and never retry initialization blindly.

在控制端执行以下命令一次。每台新虚拟机使用新存储桶。`timer` 步骤只在虚拟机的 `/run` 中临时修改调度。`partial` 在测试进程中模拟导出错误，并拦截任何删除快照的尝试。失败时检查实际状态，切勿盲目重试初始化。

```bash
python3 -Bu v21_backup.py vault provision wizard rerun timer recover partial lease
```

`lease` запускает установленный Restic с вымышленной описью и отдельным HTTP-ответчиком на loopback. До ответа проверка имитирует отказ родителя и закрывает его дескриптор, проверяет занятую блокировку, завершает только тестового потомка и проверяет снятие блокировки.

`lease` runs the installed Restic with synthetic evidence and a separate loopback HTTP stub. Before any response the test simulates a supervisor error, closes its descriptor, checks contention, stops only the test child and verifies release.

`lease` 使用已安装的 Restic、合成记录和独立回环 HTTP 端点。在响应前模拟父进程异常，关闭其描述符，验证锁仍被占用，仅终止测试子进程并核对锁已释放。

### Недельная выборка · One week of samples · 一周样本

В той же лаборатории проверьте отдельный приёмник на хосте панели. В контейнере без внешней сети тест создаёт синтетическую неделю и проверяет чтение, подписанную доставку и её повтор. В лимит 128 МиБ входят тестовый клиент и приёмник. Используются loopback и заголовок прокси, без TLS.

In the same lab, test a separate receiver on the panel host. A container with no external network seeds a synthetic week and exercises reads, signed delivery and a duplicate. Its 128 MiB limit covers both the client and receiver. This test uses loopback and a proxy header without TLS.

在同一实验环境的面板主机上测试独立接收端。在无外部网络的容器内生成一周的合成样本，检查读取、签名提交和重复提交。客户端与接收端共用 128 MiB 限额。测试仅使用回环地址和代理头，不使用 TLS。

```bash
python3 -Bu v21_week.py
```

## 3 · Stable

На панели 24.04 можно отдельно проверить путь через ответы 4.7.11 и 4.7.13. Нужен чистый стенд без прежних `copy.age`, `copy.agekey` и `migrated.age`. Кандидат и `candidate.bundle` должны совпадать. Это реальные операции на одноразовой машине с подставленной версией из ленты. При любой остановке проверьте статус и бронь до дальнейших действий.

On the 24.04 panel, optionally exercise the 4.7.11 and 4.7.13 feed answers. Require a clean lab with no prior `copy.age`, `copy.agekey` or `migrated.age`. Match the checkout to `candidate.bundle`. The feed version is simulated, with real changes on the disposable machine. Check status and reservation on any interruption before proceeding.

在 24.04 面板可单独验证 4.7.11 和 4.7.13 的版本响应。实验环境中不能留有旧 `copy.age`、`copy.agekey` 或 `migrated.age`，源码须与 `candidate.bundle` 一致。版本通知为模拟数据，操作会真实变更一次性虚拟机。若中断，继续前检查状态与保留锁。

```bash
python3 -Bu v21_stable.py before 4.7.11 4.7.13 after
python3 -Bu v21_backup.py recover
```

## 4 · Клиент и интерфейс · Client and UI · 客户端与界面

Запускайте актуальный драйвер из чистой копии `main` под отдельной непривилегированной учётной записью. Нужны теги 2.0.0, 2.1.0 и 2.1.1, локальные Playwright Core и Chrome. Задайте `revision` независимо проверенным полным SHA 2.1.0. Сверка тегов идёт через организацию, загрузка через проверенный клиент 2.1.1. Для старых программ адрес и сверенные SHA воспроизводятся локально. Браузер проверяет интерфейс текущего дерева.

Run the current driver from a clean `main` checkout on a separate unprivileged account with tags 2.0.0, 2.1.0 and 2.1.1, local Playwright Core and Chrome. Set `revision` to the independently verified full 2.1.0 commit. Tags are checked against the organization and downloads use the verified 2.1.1 bridge. Legacy programs receive the historical origin and verified tag results offline. The browser checks the current tree.

请在独立的非特权账户中使用干净 `main` 副本中的当前驱动程序。需要 2.0.0、2.1.0 和 2.1.1 标签、本地 Playwright Core 及 Chrome。将 `revision` 设为独立核验的 2.1.0 完整提交 SHA。标签通过组织核验，下载使用已核验的 2.1.1 客户端。旧程序离线获取旧源标识和核验结果。浏览器检查当前版本的界面。

```bash
python3 -Bu v21_client.py --new "$revision" --published
CHROME=/usr/bin/google-chrome node v21_browser.cjs
```

Для отдельной проверки регистрации начните с нового пустого стенда по разделу 1. Вместо создания `candidate.bundle` и запуска двух ВМ выполните только следующие команды.

For the separate registration check, start with a new marked lab as in section 1. Replace the `candidate.bundle` step and both VM starts with the commands below.

单独验证注册时，按照第 1 节新建带标记的空环境。使用以下命令替代创建 `candidate.bundle` 和启动两台虚拟机的步骤。

```bash
python3 -Bu - "$revision" <<'PY'
import sys
import archive_source
import v21_charts as charts
revision = sys.argv[1]
archive_source.bundle("v2.1.0", revision)
charts.guided("24.04", "published", released=revision)
PY
python3 -Bu v21_fault.py published "$revision"
```

## 5 · Очистка · Cleanup · 清理

После сверки журналов проверьте маркировку и остановите только свои ВМ штатной командой ниже. Сверьте освобождение портов и отсутствие своих процессов. Остановите и удалите отдельный контейнер RustFS с его тестовыми данными и удалите только свои временные ключи, образы, копии и каталог эксперимента по [правилам стенда](README.md). Не используйте общую очистку.

After reviewing the logs, check ownership and use the command below to shut down only your guests. Verify port release and process exit. Dispose of the dedicated RustFS container and its data, then remove only your own temporary keys, images, copies and lab directory following the [lab cleanup rules](README.md). Never run a global prune.

核实日志和归属后，通过下方命令仅关闭本次创建的虚拟机。核实端口和进程已释放。删除专属 RustFS 容器及其测试数据，然后按照[实验清理规则](README.md)仅移除本次临时密钥、镜像、副本和实验目录。切勿执行全局清理。

```bash
python3 -Bu pair.py destroy
```
