# Статическая разведка прошивки (firmware RE)

Справочник по результатам **статического** анализа прошивки весов BOOKOO Themis
Ultra. Анализировались только скачанные образы из
[`bookoo-firmware-backup`](../../bookoo-firmware-backup) — к весам по BLE не
подключались, на устройство ничего не писали, прошивку не исполняли. Эталон
основного образа — **Themis Ultra V4.0.5** (`v4.0.5.1215-748ce9d`), сравнения — с
V4.0.1 INTERNAL … V4.0.4 и с Themis Mini.

Каждое утверждение помечено уровнем уверенности:
- **[код]** — подтверждено в дизассемблере (указан адрес функции/строки);
- **[вывод]** — логический вывод из кода/строк/структуры, не прослежен побайтно;
- **[гипотеза]** — предположение, требует проверки.

Адреса даны в виртуальном пространстве: **vaddr = 0x26000 + смещение_в_bin**.
Внешние факты снабжены ссылкой на источник.

> Официальная спецификация протокола:
> <https://github.com/BooKooCode/OpenSource/blob/main/bookoo_ultra_scale/protocols.md>
> Проверенные на железе дополнения: [`protocol-notes.md`](protocol-notes.md).
> OTA-сервер и формат поставки: [`firmware.md`](firmware.md).

---

## 1. Структура образа и DFU-пакет

### 1.1 DFU-пакет (Nordic Secure DFU)

Каждый zip — Nordic Secure DFU package: `manifest.json` + `application.dat`
(init packet, protobuf по `dfu-cc.proto`) + `application.bin` (сам образ). init
packet разобран скриптом [`tools/fw-re/dat_decode.py`](../tools/fw-re/dat_decode.py).

Содержимое init packet (`application.dat`) для всех образов Ultra и Mini **[код]**
(одинаковая структура, отличаются `fw_version`, `app_size`, хэш, подпись):

| Поле (InitCommand) | Значение | Примечание |
|---|---|---|
| `fw_version` | 401 / 403 / 404 / 405 (Ultra); 143 / 150 (Mini) | тот же код, что весы отдают по BLE командой `0x0A` |
| `hw_version` | **52** | nRF52832 |
| `sd_req` | **0x0101** | требуемый SoftDevice FWID |
| `type` | APPLICATION | обновляется только приложение (не SD, не bootloader) |
| `sd_size`, `bl_size` | 0 | в пакете нет SD/bootloader |
| `app_size` | = размеру `application.bin` | |
| `hash` | SHA256 (32 байта) | хэш образа |
| `is_debug` | 0 | релизный пакет (при 1 bootloader пропускал бы проверки версий) |
| `boot_validation` | `VALIDATE_GENERATED_CRC` | как bootloader валидирует образ при каждом старте |
| подпись | **ECDSA_P256_SHA256**, 64 байта | подпись init packet |

`sd_req = 0x0101` → **SoftDevice S132 v7.2.0** (Nordic FWID 0x0101, подтверждено
Nordic DevZone[^fwid]). S132 7.2.0 входит в nRF5 SDK 17.1.x[^sdk] и свободно
скачивается у Nordic. **[код]+внешний источник**

### 1.2 Карта flash nRF52832 (512 KiB)

```
0x00000000  MBR (Nordic Master Boot Record)
0x00001000  SoftDevice S132 v7.2.0            (занимает до 0x26000)
0x00026000  APPLICATION  <-- наш application.bin грузится сюда
    ...     (application + app data/настройки, если хранятся во внутренней flash)
0x000XX000  MBR params page / bootloader settings
0x000YY000  Nordic Secure Bootloader          (у вершины flash)
0x0007F000  bootloader settings / MBR params
0x10001000  UICR (в т.ч. APPROTECT @ 0x10001208)
```

Адрес загрузки приложения **0x26000** подтверждён таблицей векторов образа
(скрипт [`tools/fw-re/hdr.py`](../tools/fw-re/hdr.py)) **[код]**:

- initial SP = `0x2000c750` (RAM), reset = `0x00026489` (Thumb), все обработчики
  исключений попадают в диапазон `[0x26000, 0x26000+app_size)`. Это однозначно
  фиксирует базу 0x26000, что совпадает с концом области S132 7.2.0.
- Для V4.0.1 и Mini база та же 0x26000, reset тот же `0x00026489` — одинаковый
  стартовый код/компоновка. SP отличается (разный размер RAM-данных).

> Прочитать прошивку назад с весов по BLE нельзя (Secure DFU только пишет). Образ
> bootloader и SoftDevice в бэкапе отсутствуют — у нас только `application`.

### 1.3 Тулчейн и рантайм (по строкам) **[вывод]**

- Nordic **nRF5 SDK 17.1.x** + **S132 v7.2.0** (строки `NRF_ERROR_*`,
  `sd_softdevice_vector_table_base_set`, `Setting vector table to bootloader`).
- Логирование **NRF_LOG через SEGGER RTT** включено в релиз: строки
  `rtt_log_backend`, `LOGGER`, `%sLogs dropped (%d)%s`, обильные отладочные строки
  с именами модулей (`App.FSM`, `App.FSMreq`, `App.Store`). Это важно для раздела
  модификации: при доступе к отладочному порту логи читаются «из коробки».
- Собственный слой хранилища во внешней SPI-flash (см. §5).

---

## 2. Как воспроизвести анализ

Инструменты (macOS): `radare2 6.2.6` (`brew install radare2`), Python 3.12 в
изолированном `uv`-venv с `capstone`, `protobuf`, `unicorn`. Ghidra не
использовалась. Образы распаковываются в **отдельную пустую** папку; скрипты
лежат отдельно и получают путь к образу аргументом; Python запускается с `-I`.

```sh
# 1) распаковать копии (untrusted data — в отдельный каталог)
mkdir -p fw-re/extract/v405 && unzip -o UltraScale_v4.0.5.1215_*.zip -d fw-re/extract/v405

# 2) разобрать init packet
python3 -I tools/fw-re/dat_decode.py fw-re/extract/v405/application.dat

# 3) таблица векторов / база загрузки
python3 -I tools/fw-re/hdr.py 0x26000 fw-re/extract/v405/application.bin

# 4) строки со смещениями (vaddr = 0x26000 + смещение)
strings -n 4 -t x fw-re/extract/v405/application.bin > v405.strings

# 5) radare2: raw Thumb, база 0x26000. ВАЖНО: нужен полный aaa (один aa находит
#    только entry); echo в скриптах пишется как ?e; -i scriptfile здесь падал,
#    работает только -c '...'
r2 -2 -q -a arm -b 16 -m 0x26000 -c 'e anal.timeout=400; e anal.jmp.tbl=true; aaa; afl' \
   fw-re/extract/v405/application.bin

# поиск switch-таблиц и сравнений-с-константами
python3 -I tools/fw-re/scan.py tbb 0x26000 fw-re/extract/v405/application.bin
python3 -I tools/fw-re/scan.py cmps 0x26000 fw-re/extract/v405/application.bin

# 6) пробный прогон в эмуляторе до первой периферии (см. §9)
python3 -I tools/fw-re/emu_trial.py fw-re/extract/v405/application.bin
```

Скрипты: [`dat_decode.py`](../tools/fw-re/dat_decode.py) (raw-protobuf декодер
init packet), [`hdr.py`](../tools/fw-re/hdr.py) (таблица векторов/база),
[`scan.py`](../tools/fw-re/scan.py) (capstone-скан: `cmps`/`tbb`/`disp`/`win`),
[`emu_trial.py`](../tools/fw-re/emu_trial.py) (Unicorn-прогон до первой периферии).

> Замечание по radare2: линейный проход capstone по сырому образу рассинхронизируется
> на литеральных пулах и пропускает `tbb`/`tbh`; для switch-таблиц надёжнее r2
> (`/ad/ tbb`, `aaa` + `pdf`).

---

## 3. Таблица BLE-команд

GATT-сервис `0x0FFE`; команды пишутся **с подтверждением** на `0xFF12`, ответы
приходят уведомлениями туда же (проверено на железе, см. protocol-notes).

**Диспетчер команд — `fcn.0002c4c8`** (вызывается из `fcn.0002c468` @0x2c4b6).
**[код]** Он ссылается на все три строки-ошибки: «Invalid command length: %d»
(vaddr 0x2c904), «Invalid command from the client!» (0x2c8e0), «Unsupported
command» (0x2cfe0).

Проверки до диспетчеризации **[код]**:
- длина пакета **3–13 байт** (`cmp len,3`/`cmp len,0xd`);
- `buf[0]==0x03` (PRODUCT) и `buf[1]==0x0A` (TYPE) — иначе тихий выход (0x2c50a);
- команды `0x21`/`0x22` имеют 13-байтную полезную нагрузку (остальные — 6 байт);
- диспетчеризация: `cmp cmd,0x27; bhs default` → **`tbh [pc, cmd, lsl 1]`**,
  halfword-таблица на **0x2c582**, 40 входов (cmd ≤ 0x26); «мусорная корзина»
  (Unsupported) = 0x2cf86;
- проверка XOR-контрольной суммы входящего пакета — **[вывод]** (пакет проходит
  через `fcn.00026546` + `fcn.0002fc44` до switch; побайтно не прослежено).

Легенда статуса: **DOC** — в официальной спецификации / protocol-notes;
**HW** — проверено на железе (protocol-notes, V4.0.5); **FW-only** — обрабатывается
прошивкой, но не описано в спецификации.

| cmd | handler (vaddr) | действие | статус |
|---|---|---|---|
| `0x01` tare | 0x2c5d0 | FSM-request 8 | DOC, HW |
| `0x02` beep | 0x2c622 | конфиг `sound_gear`/`sound_enable` (0–3) | DOC, HW |
| `0x03` auto-off | 0x2c686 | конфиг `standby_min` (5–30 мин) | DOC |
| `0x04` timer start | 0x2c6f0 | FSM-request 4 | DOC, HW |
| `0x05` timer stop | 0x2c736 | FSM-request 5 | DOC, HW |
| `0x06` timer reset | 0x2c77e | FSM-request 6 | DOC, HW |
| `0x07` tare&start | 0x2c7c2 | FSM-request 7 | DOC, HW |
| `0x08` flow smoothing | 0x2c844 | конфиг `smooth_enable` | DOC |
| `0x09` **calibrate** | 0x2c882 | ставит запрос калибровки | DOC (на железе не трогали) |
| `0x0A` get-version | 0x2cb58 | `fcn.0002d840` → ответ типа `0x0C` | DOC, HW |
| `0x0B` auto-stop | 0x2c8b6 | конфиг `timing_auto_stop`/`ratio_auto_stop`/`auto_stop_method` | DOC |
| `0x0C` set-mode | 0x2c9b2 | режим+подрежим, FSM-request 0x1a | DOC, HW |
| `0x0D` set-powder | 0x2ca2a | BE u16 (г×10) → доза | DOC, HW |
| **`0x0E`** | 0x2caf6 | 1 байт → FSM-request 0x19 | **FW-only** |
| **`0x0F`** | 0x2cb2c | `fcn.0002d9c4` — info-блок (SN128+версия) | **FW-only** (app шлёт при коннекте) |
| **`0x10`** | 0x2cb36 | конфиг `touch_guard` (блокировка сенсорных кнопок) + version reply | **FW-only** |
| **`0x11`** | 0x2cb62 | конфиг `oz_disable` (вкл/выкл унцию) | **FW-only** |
| **`0x12`** | 0x2cc4c | конфиг `weight_limit` | **FW-only** |
| **`0x13`** | 0x2cc68 | конфиг `body_color` (цвет корпуса) | **FW-only** |
| **`0x14`** | 0x2cc42 | `fcn.0002d30c` — отправка data/settlement-пакета | **FW-only** |
| `0x15` **shutdown** | 0x2cc84 | DATA2/3==0 → выключение | DOC (на железе не трогали) |
| **`0x16`** | 0x2ccbe | конфиг-bool (вероятно `heavy_powder`) | **FW-only** / [вывод] |
| `0x17` | → default | не поддержан | — |
| `0x18` ready-control | 0x2cd52 | FSM-request 0xa | DOC, HW |
| `0x19`–`0x1F` | → default | не поддержаны | — |
| **`0x20`** | 0x2cdee | чтение param-слотов 5 и 6 (`fcn.00030384`) — заводские/калибровочные параметры | **FW-only, ЧУВСТВИТЕЛЬНО** |
| **`0x21`** | 0x2cf04 | `fcn.00031e54(0,…)` — **запись заводского SN** (13 байт), «Invalid factory SN data» | **FW-only, ОПАСНО** |
| **`0x22`** | 0x2cf36 | `fcn.00031e54(1,…)` — вариант заводского SN (13 байт) | **FW-only, ОПАСНО** |
| **`0x23`** | 0x2cf76 | `fcn.0002db40(0)` — push info/state-блока в app | **FW-only** (app шлёт при коннекте) |
| **`0x24`** | 0x2cf7a | `fcn.0002db40(1)` — push info/state-блока в app | **FW-only** (app шлёт при коннекте) |
| `0x25` keep-awake | 0x2c6ba | `fcn.000303e0` сброс таймера автовыключения | DOC, HW |
| **`0x26`** | 0x2cbd2 | DATA2 → конфиг-bool (вероятно `mass_unit`) | **FW-only** / [вывод] |
| `0x00` | → default | не поддержан | — |

**Недокументированные команды, реально обрабатываемые прошивкой:** `0x0E`, `0x0F`,
`0x10`, `0x11`, `0x12`, `0x13`, `0x14`, `0x16`, `0x20`, `0x21`, `0x22`, `0x23`,
`0x24`, `0x26`. **[код]** Диспетчеризация и вся jump-таблица — подтверждены в коде;
точный конфиг-ключ для `0x16`/`0x26` и побайтная семантика info-push команд
(`0x0F`/`0x14`/`0x23`/`0x24`) — **[вывод]** из соседнего пула строк и общих
функций-отправителей.

> Типы ответных/нотификационных пакетов: `0x0B` weight, `0x0C` firmware/version,
> `0x0D` auto-event, `0x0E` mode-state (недокументирован, см. protocol-notes),
> `0x0F` powder. Все ответы строятся/шлются через общий TX-контекст по глобали
> **0x200036a4** (`ldr r0,[r5,8]; …mvneq r0,5` = ошибка «не подключено»). **[код]**

---

## 4. Скрытая текстовая консоль (не по BLE)

В образе есть **полноценная текстовая командная консоль** — `fcn.0003cb34`
(сравнение токенов через `strcmp` = `fcn.0002662c`). **[код]** Команды:

- `reset` → «mcu reset...» (сброс MCU, `fcn.0003035c`);
- `store` → «config store.»; `restore` → «config restore factory.»;
- `erase_all` → «erase all ext flash data.» (`fcn.00035cd0`) — стирание внешней flash;
- `wakeup` / `sleep` → «Soft wakeup.» / «Soft sleep.»;
- `run_mode`, `mode_mask` → «Mode mask must set in [1, 15].», «Invalid Mode Code»;
- `get_info` с подкомандами: `version`, `commit_ts`, `compile_ts`, `author`,
  `chip_uid`, `ext_uid`, `ext_write_nb`, `dev_state`, `r_param`, `d_param`.

**Канал ввода — НЕ BLE. [код]** Ни один handler диспетчера `0xFF12` не передаёт
данные в консоль; Nordic UART Service (база UUID `6e400001-…`) в образе
отсутствует, строк `uart`/`recv` нет. Консоль вызывается только из `fcn.0003dce0`
(@0x3dd08), у которого **нет разрешённого вызывающего** — вызов по указателю
(callback-таблица). Вывод: консоль доступна через **RTT/отладочный порт или
заводскую оснастку**, не удалённо. Это делает `erase_all`, `restore`, запись
параметров безопасными от удалённого злоупотребления, но интересными при наличии
отладочного доступа (см. §7).

---

## 5. Периферия и датчики

Весь вывод ниже — по строкам (имена модулей/ошибок), именам конфиг-ключей и
косвенным признакам. Точные GPIO-номера/регистры статически без модели пинов не
восстановлены (открытый вопрос, §10).

| Узел | Что найдено | Уверенность |
|---|---|---|
| **Внешняя SPI NOR flash** | Драйвер с таблицей JEDEC-производителей: `Atmel`, `Cypress`, `ESMT`, `Fudan`, `Fujitsu`, `GigaDevice` (+ прочие). Строки «Flash device initialization failed», «4-Byte addressing mode failed», «Flash chip erase/write SPI communicate error», «Flash device reset failed». Хранилище: `ext_store`, `ext_uid`, `ext_write_nb`. | **[код]** (внешняя SPI-flash есть; конкретный чип — по JEDEC ID в рантайме) |
| **АЦП веса (тензодатчик)** | Конфиг-ключи `sensor_type`, **`mass_cali_k`** (калибровочный коэффициент усиления). Калибровочный КМ-автомат: «WORKING_CALIBRATE», «WAKEUP_CALIBRATE», «Calibration done, going to mode: %d». Отдельного строкового имени чипа АЦП (HX711/CS1237/ADS1232/NAU7802) в образе нет. | **[вывод]**: внешний прецизионный АЦП (24-бит класс), тип выбирается `sensor_type`; конкретная микросхема — **[гипотеза]** (§10) |
| **Встроенный АЦП nRF (SAADC)** | Строка `SAADC`, конфиг `power_calc`, «In charging», «Low power protection». | **[вывод]**: SAADC для измерения напряжения батареи, не для веса |
| **Сенсорные кнопки** | Обработчик `fcn.00033528`: «touch_guard», «Right button first click released», switch на 23 входа (коды кнопок/жестов). Команда `0x10` = `touch_guard` (блокировка кнопок). | **[код]**: ёмкостные (touch) кнопки, минимум левая/правая |
| **Дисплей** | Состояние «Display test transition rejected from state %u»; конфиг `animation_cycle` (анимации). Драйверных строк (SSD1306/SH1106/ST77xx) нет. | **[вывод]**: графический/сегментный дисплей с анимациями есть; контроллер неизвестен (§10) |
| **Зуммер** | `PWM`, команда `0x02` beep, конфиг `sound_gear`/`sound_enable` (уровни 0–3). | **[вывод]**: зуммер через PWM |
| **Зарядка/батарея** | «In charging», «Low power protection», `power_calc`, батарея в weight-пакете. | **[код]** (детекция зарядки есть; контроллер заряда не идентифицирован) |
| **TWI / I²C** | Строки `NRF_ERROR_DRV_TWI_ERR_*` (это generic SDK, не доказывает наличие устройства). Явного I²C-датчика (акселерометр/гироскоп) по строкам **не найдено**. | **[вывод]**: отдельного motion-сенсора, вероятно, нет |
| **Прочее** | `GPIOTE`, `SPI`/`SPIM`, `chip_uid` (UID nRF), `commit_ts`/`compile_ts`/`author` (метаданные сборки). | **[код]** |

Полный набор конфиг-полей (структуры `sys_config`/`dev_config` во внешней flash),
найденный в пуле строк: `animation_cycle`, `dev_name`, `sensor_type`,
`mass_cali_k`, `mode_mask`, `standby_min`, `sound_gear`, `sound_enable`,
`smooth_enable`, `oz_disable`, `weight_limit`, `body_color`, `heavy_powder`,
`auto_stop_method`, `timing_submode`, `touch_guard`, `mass_unit`, `power_calc`,
`button_mgnt`, `factory_sn_v1`, `dev_state`, `dev_status`, `hardfault`. **[код]**

Заводской серийный номер хранится как `factory_sn_v1` («SN2500…», строки SN128);
записывается командами `0x21`/`0x22` и из заводской консоли (§4). **[код/вывод]**

---

## 6. Диффы версий

Сравнение по множеству строк (`comm` по уникальным строкам образов). **[код]**

- **V4.0.1 INTERNAL → V4.0.3**: добавлены заводской SN (`factory_sn_v1`, «Invalid
  factory SN data»), строгая валидация команд («Invalid command from the client!»,
  «Invalid command length»), подрежимы timing/ratio («Submode parameter is
  read-only», «Submode cache rollback»), `oz_disable`, механика «retained params».
  Версия в образе: `v4.0.1.0907-modified` → `v4.0.3.1030-modified` →
  `v4.0.3.1130-0e61bed`.
- **V4.0.3.1130 → V4.0.4**: добавлены маска режимов и подрежимы — `timing_submode`,
  «Mode mask must set in [1, 15].», «Mode input rejected: %u», события авто-режима
  «auto start», «auto rearm peeling exit», «auto ready flowrate reset». Это эпоха
  нового пакета типа `0x0E` (mode-state) и команды `0x18` ready.
- **V4.0.4 → V4.0.5**: новых заметных строк нет — рефайн/багфиксы. Версия
  `v4.0.4.1130-6f45eea` → `v4.0.5.1215-748ce9d`.
- Размеры `application.bin`: 131168 (4.0.1) → 137320 (4.0.3) → 135060 (4.0.3.1130)
  → 139172 (4.0.4.1119) → 136896 (4.0.4.1130) → 137800 (4.0.5).

**Mini vs Ultra**: та же база 0x26000, тот же стартовый код (reset `0x00026489`),
тот же `sd_req` S132 7.2.0, тот же формат init packet и подпись. Версии Mini
независимы (`v1.4.3.1117`, `v1.5.0.0806-modified`), образ меньше (меньше периферии).
Прошивки — из одной кодовой базы. **[код/вывод]**

---

## 7. Модификация: что возможно и какие риски

### 7.1 Secure DFU и подпись

- Пакет обновления подписан **ECDSA P-256 / SHA-256** (подпись в `application.dat`,
  §1.1). Проверку делает **bootloader**: в нём «зашит» **публичный ключ** (массив
  `pk` в `dfu_public_key.c`). В **application** публичного ключа нет и быть не
  должно — приложение само ничего не проверяет, вся верификация на стороне
  bootloader. **[код/вывод]**
- Практический смысл: **нельзя залить свою модифицированную прошивку обычным
  путём DFU**, не имея приватного ключа BOOKOO. Любая подмена `.bin` ломает и
  SHA256 в init packet, и ECDSA-подпись пакета. Пересобрать корректную подпись без
  приватного ключа невозможно. **[вывод]**
- Дополнительный слой: `boot_validation = VALIDATE_GENERATED_CRC` — bootloader
  при каждом старте проверяет CRC приложения (защита от повреждения, не
  криптографическая). **[код]**
- **Buttonless DFU** присутствует (сервис `0xFE59`, строки «Power management
  allowed to reset to DFU mode», «Setting vector table to bootloader»). Вход в
  DFU — через запись в характеристику управления сервиса `0xFE59` (как это делает
  официальное приложение перед OTA). Это лишь способ *входа* в bootloader; он всё
  равно примет только подписанный пакет. **[код/вывод]**
- Настройка смены имени в buttonless DFU отключена: «The bootloader has write
  protected its settings page … NRF_BL_SETTINGS_PAGE_PROTECT=0» → settings page
  защищена. **[код]**
- **Откат версий / `fw_version` / `sd_req` / `hw_version`**: init packet несёт
  `fw_version` (401…405). Если в bootloader включён downgrade-prevention, он
  отвергнет пакет с `fw_version` меньше установленного (откат V4.0.5→V4.0.1 может
  не пройти). Включён ли он — по одному application не видно. `sd_req` должен
  совпасть с установленным SD (S132 7.2.0), `hw_version=52` — с чипом. **[гипотеза]**

### 7.2 Аппаратный путь (SWD)

- Отладка — **SWD на nRF52832**. Если **APPROTECT** включён, штатно подключиться
  нельзя (доступен только CTRL-AP для recovery).
- Публичное исследование **LimitedResults, 2020, «nRF52 Debug Resurrection
  (APPROTECT Bypass)»**[^lr1][^lr2]: инъекция сбоя (вольтажный glitch по линии DEC1)
  в момент инициализации NVMC «воскрешает» отладочный доступ, несмотря на
  APPROTECT. **nRF52832 подтверждён как уязвимый** (как и весь ряд nRF52). Это
  silicon-баг, «не патчится без ревизии кремния». Оговорка: на **поздних ревизиях**
  nRF52 Nordic ввёл «secure APPROTECT» (APPROTECT включён по умолчанию, требует
  явного отключения из прошивки) — на свежем кремнии 2026 г. защита может быть
  жёстче; применимость glitch к конкретному экземпляру — **[гипотеза]**, зависит
  от ревизии чипа.
- Через glitch можно снять дамп flash/UICR и вернуть устройство в «development
  mode», перепрошив патченный UICR. Атака требует вскрытия корпуса, пайки и
  оборудования (осциллограф + glitcher). **[внешний источник]**

### 7.3 Полная перепрошивка своей прошивкой (ERASEALL/recover)

- Владелец всегда может через CTRL-AP сделать `nrfjprog -f NRF52 --recover`
  (ERASEALL): стирается **весь** flash + UICR, APPROTECT снимается. После этого
  можно залить по SWD **свою** связку MBR+SoftDevice+bootloader+application.
- **Что теряется безвозвратно:**
  - заводская **калибровка тензодатчика** (`mass_cali_k`) и прочие заводские
    параметры (`sensor_type`, `factory_sn_v1`, …), если они во внутренней flash/UICR;
  - заводской серийный номер (`factory_sn_v1`);
  - оригинальный **bootloader с публичным ключом** (обратно штатный OTA уже не
    поставить без оригинального bootloader);
  - при ошибке — «кирпич» до повторной перешивки по SWD.
- Для своей прошивки нужен **S132 v7.2.0** (свободно у Nordic, nRF5 SDK 17.1.x[^sdk])
  и свой bootloader (или запуск приложения без bootloader, если не нужен OTA).
- **Рекомендация перед любыми экспериментами:** сначала снять полный дамп flash+UICR
  (через SWD, если APPROTECT не мешает, либо после recover — но recover уже стирает),
  чтобы сохранить калибровку. Снять дамп на заблокированном устройстве **без**
  glitch-атаки нельзя.

---

## 8. Эмуляция и стенд

Цель — проверять поведение прошивки без риска для весов.

### 8.1 Пробный прогон в Unicorn (сделан) **[код]**

[`tools/fw-re/emu_trial.py`](../tools/fw-re/emu_trial.py): образ смонтирован на
0x26000, RAM на 0x20000000, старт с reset-вектора; системные регионы (FICR/UICR/
SCS/ROM-table) лениво мапятся нулями; останов на первом обращении к nRF-периферии
(0x40000000–0x50000000) или SVC.

Результат: выполнено **49 704 инструкции** стартового кода (SystemInit, копирование
data/bss, ранняя инициализация), затем первое обращение к периферии —
**`0x40011504` = RTC1 COUNTER** (app_timer) на pc `0x355da`. Вывод: чистую
CPU-логику (без периферии и SoftDevice) Unicorn исполняет; дальше нужна модель
RTC/таймеров, SPI-flash, SAADC и, главное, SoftDevice.

Для чего Unicorn реально годится: трассировать **изолированные алгоритмы** —
XOR-контрольную сумму, разбор weight-пакета, парсер текстовой консоли (§4), мат.
обработку веса — подавая вход в регистры/память и заглушая периферию. Для всей
прошивки целиком — нет. **[вывод]**

### 8.2 Полноценная эмуляция BLE — нереалистично **[вывод + внешние факты]**

- Прошивка критически зависит от **SoftDevice S132 7.2.0**: это проприетарный BLE-
  стек, приложение общается с ним через SVC и защищённые регистры, компоновка
  приложения на 0x26000 подразумевает SD на 0x0–0x26000.
- **Renode**: есть платформа nRF52840 (и community-описания nRF52832), но **радио
  BLE и SoftDevice не моделируются** — запустить реальный BLE-стек нельзя. Годится
  максимум для не-BLE-частей с заглушками.
- **QEMU**: нет поддержки nRF52+BLE (есть microbit/nRF51 без SoftDevice). Непригоден.
- **Unicorn**: только CPU, всю MMIO (SAADC, SPI-flash, GPIO, RTC/таймеры) и все
  SVC SoftDevice пришлось бы заглушать вручную — целиком прошивку не поднять.
- **Rehosting (HALucinator / Fuzzware / avatar2)**: Fuzzware умеет авто-моделировать
  периферию фаззингом и мог бы прогонять, например, парсер BLE-команд (§3), если
  заглушить SoftDevice-SVC; avatar2 умеет форвардить периферию на реальное железо.
  Всё это — большой объём настройки; радио/тайминги BLE всё равно не эмулируются.
  Реалистично только как «фаззинг парсера на столе», не как «весы в эмуляторе».

### 8.3 Живой стенд — наиболее реалистичный путь **[вывод]**

- **nRF52832-DK (PCA10040, ~$50)** со встроенным J-Link: прошить S132 7.2.0 + наш
  `application.bin` и гонять **BLE-протокол** (диспетчер §3, ответы, режимы) с
  телефона/ПК. Плюс — RTT-логи (§1.3) читаются сразу.
- Чего не будет на DK: тензодатчика (вес = 0/мусор), дисплея, ёмкостных кнопок,
  контроллера заряда. Прошивка ожидает конкретный `sensor_type`/пины — дешёвый
  модуль HX711 «из коробки» не подойдёт без совпадения конфигурации.
- Вывод для нас: стенд на DK хорош для изучения и безопасного перебора **BLE-команд**
  и чтения RTT-логов; физику весов на нём не воспроизвести. Это дешевле и
  практичнее любой попытки эмуляции с BLE.

**Оценка реалистичности для нас:** Unicorn для отдельных функций — **реально,
дёшево** (уже работает). Renode/Fuzzware для BLE — **нереалистично** (нет модели
SoftDevice/радио). DK-стенд для BLE+RTT — **реально**, но без сенсорной физики;
требует покупки платы.

---

## 9. Открытые вопросы и что проверить на железе

### 9.1 Открытые вопросы (статика не доказала)

- Конкретная микросхема **АЦП тензодатчика** (HX711/CS1237/ADS1232/NAU7802/…):
  имени в образе нет, нужен анализ пинов/SPI-тайминга или вскрытие корпуса.
- Контроллер **дисплея** и его шина (строк драйвера нет).
- Конкретный чип **внешней SPI-flash** (определяется по JEDEC ID в рантайме).
- Контроллер **заряда** батареи.
- Точный конфиг-ключ команд `0x16` и `0x26` (вывод, не подтверждён побайтно).
- Включён ли в bootloader **downgrade-prevention** (возможен ли откат V4→V4.0.1).
- Ревизия кремния nRF52832 (определяет применимость APPROTECT-glitch).
- Побайтная семантика info-push команд `0x0F`/`0x14`/`0x23`/`0x24` (что именно в них).

### 9.2 Безопасные тесты по BLE (на `0xFF12`, с подтверждением)

Эти команды только читают/шлют и легко обратимы; хорошо бы снять, что приходит в
ответ:
- `0x0A` version, `0x0F`, `0x23`, `0x24` — наблюдать info/state-пакеты (что в них);
- `0x14` — какой data/settlement-пакет приходит;
- `0x25` keep-awake — уже проверено (без ответа);
- переключение режимов `0x0C` и `0x18` — уже проверено.

Обратимые, но меняют пользовательские настройки (ставить назад прежнее значение):
- `0x10` `touch_guard` (блокировка сенсорных кнопок — проверить вкл/выкл и как
  разблокировать!), `0x11` `oz_disable`, `0x12` `weight_limit`, `0x13` `body_color`,
  `0x16`, `0x26`, `0x02` beep, `0x03` auto-off, `0x08` smoothing, `0x0B` auto-stop.

### 9.3 ⚠️ ОПАСНЫЕ — НЕ слать без крайней необходимости

- **`0x09` calibrate** — запускает калибровку; собьёт заводскую `mass_cali_k`,
  весы станут врать до повторной корректной калибровки.
- **`0x15` shutdown** — выключение (не во время зарядки).
- **`0x21` / `0x22`** — **запись заводского серийного номера** (13-байтная
  нагрузка). Испортит `factory_sn_v1`.
- **`0x20`** — чтение/доступ к заводским/калибровочным параметрам; трактовать как
  чувствительное.
- Текстовая консоль (RTT/заводская, §4): **`erase_all`** (стирание внешней flash —
  потеря настроек/калибровки), **`restore`** (сброс к заводским), **`reset`**,
  запись параметров. По BLE недоступны, но опасны при отладочном доступе.

---

## Приложение. Хэши образов (из бэкапа)

Сверять с [`bookoo-firmware-backup/README.md`](../../bookoo-firmware-backup/README.md).
Эталон анализа: `application.bin` V4.0.5
`6f1c85b0657555eea6841acfc5112d5b66a0114d6c30ce8cbf7a16979b72a853` (sha256),
`fw_version=405`, `sd_req=0x0101` (S132 7.2.0), база 0x26000.

[^fwid]: Nordic DevZone, «DFU softdevice S132 7.2.0 version code?» — для S132 v7.2.0 Firmware ID = 0x0101. <https://devzone.nordicsemi.com/f/nordic-q-a/67234/>
[^sdk]: Nordic, nRF5 SDK v17.1.x Release Notes — поддерживаемые SoftDevices включают S132 v7.2.x. <https://docs.nordicsemi.com/r/bundle/nrf5_sdk_v17.1.0>
[^lr1]: LimitedResults, «nRF52 Debug Resurrection (APPROTECT Bypass) Part 1», 2020. <https://www.limitedresults.com/results/nrf52-debug-resurrection-approtect-bypass>
[^lr2]: LimitedResults, Part 2 — подтверждена уязвимость nRF52832/nRF52833. <https://www.limitedresults.com/results/nrf52-debug-resurrection-approtect-bypass-part-2>
