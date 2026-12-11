# brother-mfc1912wr-astra

Драйвер МФУ Brother MFC-1912WR для Astra Linux SE 1.8 «Смоленск», x86-64.
Печать и сканирование, по USB и по сети (Wi-Fi).

Готовый пакет: [`dist/brother-mfc1912wr_1.0.0-1_amd64.deb`](dist/brother-mfc1912wr_1.0.0-1_amd64.deb).

## Что это

- Собран из официальных Linux-пакетов Brother: печать `mfc1910wlpr` и `mfc1910wcupswrapper` 3.0.1-1, сканер `brscan4` 0.4.11-1.
- Файлы Brother не изменены, кроме двух: PPD и скрипт фильтра. Что изменено — написано в самих файлах и в [THIRD-PARTY.md](THIRD-PARTY.md).
- Это не официальный пакет Brother. Brother его не делала и не поддерживает.
- MFC-1912WR — та же модель, что MFC-1910W, для России. По USB устройство называет себя «MFC-1910W», идентификатор `04f9:035d`.

## Статус

Состояние проверки написано в [docs/REPORT.md](docs/REPORT.md). Коротко:

- Пакет проверен без установки на Linux: структура, контрольные суммы, разрядность бинарников, зависимости по спискам пакетов Astra 1.8, синтаксис и логика скриптов.
- **На настоящем МФУ и на настоящей Astra пакет не проверялся.** Первая установка — по инструкции ниже, потом `brother-mfc-diag` и тестовая страница.

## Установка

### Есть репозиторий Astra

```bash
sudo apt install ./brother-mfc1912wr_1.0.0-1_amd64.deb
```

apt сам поставит зависимости: `cups`, `cups-filters`, `ghostscript`, `libc6-i386`, `libsane1`, `sane-utils`, `libusb-1.0-0`, `libavahi-client3`, `libavahi-common3`, `udev`. Все они есть в основном репозитории 1.8.

### Без репозитория

1. На машине, где репозиторий той же версии обновления доступен:

   ```bash
   tools/offline-deps.sh dist/brother-mfc1912wr_1.0.0-1_amd64.deb ~/mfc-deps
   ```

2. Папку `mfc-deps` перенести на нужную машину.

3. Там:

   ```bash
   sudo dpkg -i ~/mfc-deps/*.deb
   ```

`libc6-i386` нужна обязательно. Без неё печать не работает: конвертер печати у Brother 32-битный. Сканированию она не нужна.

### Удаление

```bash
sudo apt remove brother-mfc1912wr      # настройки остаются
sudo apt purge brother-mfc1912wr        # настройки тоже удаляются
```

Очереди печати пакет не трогает. Удалить их вручную: `sudo lpadmin -x ИМЯ_ОЧЕРЕДИ`.

## Настройка

### По USB

Включить МФУ, подключить кабель, затем:

```bash
sudo brother-mfc-setup usb
```

Создаётся по одной очереди на каждое подключённое МФУ. Имя очереди: `MFC1912WR-` плюс последние четыре знака серийного номера.

Три одинаковых МФУ различаются по серийному номеру. Чтобы узнать, какой где: печатайте тестовую страницу на каждой очереди.

### По сети

IP-адрес МФУ — в отчёте о настройках сети, который печатает само устройство, или в списке клиентов Wi-Fi-роутера.

```bash
sudo brother-mfc-setup net --ip 192.168.1.50 --name mfc-kabinet1
```

Создаётся очередь печати `lpd://IP/BINARY_P1` и регистрируется сетевой сканер. Без `--name` имя будет `MFC1912WR-<последний октет IP>`.

Другой адрес принтера, если LPD не подходит:

```bash
sudo brother-mfc-setup net --ip 192.168.1.50 --name mfc-kabinet1 --uri socket://192.168.1.50:9100
```

### Доступ к сканеру по USB

Пользователь должен быть в группе `scanner`. После добавления выйти из сеанса и войти снова.

```bash
sudo usermod -aG scanner логин
```

## Проверка

```bash
brother-mfc-diag                     # вся проверка
brother-mfc-diag --usb               # только USB-устройства
sudo brother-mfc-setup test --name MFC1912WR-1234
```

`brother-mfc-diag` запускать и от root, и от пользователя, который будет сканировать. Проверка доступа к устройству относится к тому, кто запустил.

- `[FAIL]` — ошибка, код возврата 1.
- `[WARN]` — нужна проверка, код возврата 0.

Сканирование: `fly-scan` или в командной строке:

```bash
scanimage -L
scanimage -d 'brother4:bus1;dev1' --resolution 300 --format=tiff > ~/scan.tif
```

Имя устройства берётся из `scanimage -L`.

## Если не работает

| Симптом | Причина | Что делать |
|---|---|---|
| Задание падает, в `/var/log/cups/error_log` нет `ld-linux.so.2` | нет 32-битной libc | `sudo apt install libc6-i386` |
| `No such file or directory` на существующий `rawtobr3` | то же | то же |
| Задание падает, `Exec format error` | ядро не запускает 32-битные программы | `brother-mfc-diag`, смотреть строку про `rawtobr3` |
| `scanimage -L` не видит сканер | нет доступа к устройству | пользователь в группе `scanner`; повторный вход в сеанс; `brother-mfc-diag --usb` |
| Сканер виден от root, от пользователя нет | то же | то же |
| `brother4:` нет в `scanimage -L`, ошибка про библиотеку | нет `libusb-1.0-0` или `libsane1` | `brother-mfc-diag`, раздел SANE |
| Очередь создана, ничего не печатается | неверный адрес устройства | `lpstat -v`, пересоздать через `brother-mfc-setup` |

Отладка печати: одна страница с журналом драйвера.

```bash
lp -d ИМЯ_ОЧЕРЕДИ -o force-debug=1 файл.ps
```

## Почему не штатные драйверы Brother

Файлы те же. Не годится их упаковка и установщик:

1. Пакеты печати собраны только под i386. Установщик ставит их на 64-битную систему через `dpkg -i --force-all`, вырезав зависимости.
2. Установчику нужен интернет во время установки: он докачивает пакеты с `download.brother.com`.
3. Он ставит `ia32-libs` (около 0,5 ГБ) и `lib32stdc++6`. Этой модели они не нужны.
4. Он правит систему: поддельные `/etc/init.d/cups`, `lpd`, `lprng`, `cupsys`; снимает профиль AppArmor с `cupsd`; включает `cups_execmem` для SELinux.
5. Он сам создаёт очередь печати при установке пакета и угадывает адрес устройства. Для трёх одинаковых МФУ это не годится.
6. Сканер кладётся в `/usr/lib64/sane/`. SANE 1.2.1 там не ищет.
7. Регистрация сканера — дописыванием строки в чужой `/etc/sane.d/dll.conf` вместо каталога `dll.d`.
8. Фильтр печати пишет временные файлы с предсказуемыми именами в `/tmp`.
9. В `brscan-skey` файлы имеют права 0777.

## Состав пакета

| Что | Где |
|---|---|
| Фильтр CUPS | `/usr/lib/cups/filter/brother_lpdwrapper_MFC1910W` |
| PPD | `/usr/share/ppd/brother/brother-MFC-1912WR-cups-en.ppd` |
| Бинарники печати | `/opt/brother/Printers/MFC1910W/` |
| Бэкенд SANE | `/usr/lib/x86_64-linux-gnu/sane/libsane-brother4.so.1` |
| Подключение к SANE | `/etc/sane.d/dll.d/brother4` |
| Правило udev | `/lib/udev/rules.d/59-brother-mfc1912wr.rules` |
| Настройки сканера | `/etc/opt/brother/scanner/brscan4/` |
| Утилиты | `/usr/bin/brother-mfc-setup`, `/usr/bin/brother-mfc-diag`, `/usr/bin/brsaneconfig4` |

Нет в пакете: сканирование кнопкой на МФУ (`brscan-skey`), PC-FAX, инструменты старой системы lpr.

## Сборка

Нужен только Python 3 (сборка проверена на 3.15). Linux и Windows.

```bash
python3 tools/buildpkg.py --check            # проверить пакеты Brother по хешам
python3 tools/buildpkg.py                    # собрать в dist/
python3 tools/verifypkg.py                   # проверить результат
```

Списки пакетов Astra для проверки зависимений скачаны с wiki Astra и в репозиторий не входят. Если положить их рядом, проверка смотрит зависимости и по ним:

```bash
python3 tools/verifypkg.py dist/brother-mfc1912wr_1.0.0-1_amd64.deb --astra-lists 1.8-main-main.txt 1.8-ext-main.txt
```

`tools/selftest.py` с теми же списками ломает пакет двадцатью способами и смотрит, что `verifypkg.py` замечает каждую поломку.

## Лицензия

- Файлы Brother — по лицензии Brother, текст в [LICENSES/Brother-License-Agreement.txt](LICENSES/Brother-License-Agreement.txt). Лицензия разрешает распространять и изменять их. Каждый, кто получает их из этого пакета, получает те же права. Формулировка предоставления — в [THIRD-PARTY.md](THIRD-PARTY.md).
- Скрипт фильтра — GPL версии 2 или новее, [LICENSES/GPL-2.0.txt](LICENSES/GPL-2.0.txt).
- Файлы без лицензии (утилиты, правила, скрипты установки): лицензия пока не выбрана, все права сохранены.
