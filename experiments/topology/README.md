# Solo VPS topology lab

**Offline demo · Локальный пример · 离线示例**

Use Python 3.11+ from the repository root. These two commands use sample data, need no credentials and make no network requests.

```bash
python3 -IB experiments/topology/planner.py --preview < experiments/topology/examples/mini.json
python3 -IB experiments/topology/discovery/inspect_topology.py --demo
```

The first command previews a plan and the guide for each host. The second shows what an agent can infer from incomplete information. Neither grants permission to run a change. The maintained CLI manages one application host. All VM exercises below are destructive and require a dedicated disposable lab.

请在仓库根目录使用 Python 3.11 或更高版本运行示例。以上两条命令只使用模拟数据，无需凭据，也不会访问网络。正式安装仍限于一台 VPS。虚拟机实验会删除测试数据，请勿在生产环境中运行。

| Stage | Example | Scope |
| --- | --- | --- |
| P0 | [Planner](planner.py) | Simulate one host, a separate entry point or extra targets |
| P1 | [Discovery](discovery/README.md) | Read-only adapters with an offline demo |
| P2 | [Two guests](lab/README.md) | Guarded setup, independent SSH and an application managed by Coolify |
| P3 | [Routing](lab/routing/README.md) | Real TLS and local models of Cloudflare and Tunnel |
| P4 | [Recovery](lab/RECOVERY.md) | Encrypted S3 snapshots and replacement on fresh virtual disks |
| P5 | [Traffic switch](lab/MIGRATION.md) | Simulate client cutover and return after a database write |

## P0 · Локальный план маршрутов

Для проверок с адаптерами чтения см. [P1 · обнаружение инфраструктуры](discovery/README.md). Профили и результаты этих двух экспериментов раздельные.

Прототип к [ADR-0010](../../reviews/agent-topology/ADR-0010.md) и [плану](../../reviews/agent-topology/PLAN.md). Работает из корня checkout с Python 3.10+ без установки пакетов. Используйте только вымышленные данные.

```bash
python3 -IB experiments/topology/planner.py --preview < experiments/topology/examples/mini.json
```

Уберите `--preview` для короткого результата. Флаг добавляет тексты двух памяток по ролям только в JSON. На диске они не появляются. Путь и версия указаны в guide успешного расчёта. Команды status/inspect и навык пока не изменены.

| Вход | Результат |
| --- | --- |
| [single](examples/single.json) | Один сервер без внешних интеграций, NO_OP |
| [mini](examples/mini.json) | Вход и один prod. Wildcard для demo через вход, панель и webhook через Tunnel на prod. Три изменения |
| [expanded](examples/expanded.json) | Дополнительный prod и tunnel_ingress. Второй Tunnel остаётся на контроллере |

Результат SUCCESS означает только расчёт числа отличающихся маршрутов. Код 0 также для NO_OP. При BLOCKED код 2, при внутреннем сбое 1. Никакого применения, сохранения, выдачи полномочий или загрузки учётных данных. Не передавайте настоящий инвентарь. Не запускайте через shell с подстановками значений из входа.

## Граница симуляции

- schema 1 фиксирует формат. Метки машин и ключей синтетические. Поля expected описывают ожидаемую привязку, поля machine и pin — наблюдение. В прототипе обе части приходят от теста. Для реальной авторизации это непригодно.
- Версия fixture-v1 представляет вымышленную проверенную комбинацию компонентов. Снимок использует заданный момент as_of в интервале [observed, expires). Время задаётся в одинаковых условных единицах. Внешних часов нет.
- current содержит наблюдаемые маршруты. Изменение роли и удаление маршрута за пределами P0. Одно имя даёт одно отличие. Смена топологии, привязки, ревизии наблюдения или маршрута меняет simulation_id. Идентификатор не привязан к опубликованному коммиту и никогда не подходит для подтверждения.
- evidence связывает каждое нормализованное имя с владельцем, ревизией и отдельными proofs. Чужая запись, смена политики или отсутствие доказательства блокируют план. В P1 нужна независимая сверка этих утверждений. Указание one_label в примере не устанавливает правила прокси.
- Если require_restore задан как true, допускается только verified. Политика задаётся отдельно от наблюдения.
- backup моделирует результат внешней проверки. optional означает отсутствие требования только в синтетическом упражнении. verified предполагает успешную проверку восстановления. Состояния missing, expired и upload_only блокируют план. Переезд и исполнение не моделируются.
- Для точного имени и wildcard под ним нужны одинаковые prod и политика, отдельные подтверждения для обоих имён. На общем prod с разными политиками требуется authority_isolation для каждого имени. После смены цели заново проверьте эти условия. При смене политики существующего имени симулятор останавливается.
- Проверка побочных эффектов через аудит Python ограничена временем расчёта после импорта. Это регрессионный тест, а не системная песочница.

## Проверка

```bash
python3 -IB experiments/topology/test_planner.py -v
```

Для проверки воспроизводимости сравните два запуска с тем же stdin. Выход содержит одну строку JSON до 1024 байт. Детальный план, вызовы Cloudflare, S3, SSH и запись на машины исключены из прототипа.
