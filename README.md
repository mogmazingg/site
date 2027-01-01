# GOMAZING Music

Статический сайт-каталог и онлайн-плеер музыки для сервера **VAYRIX Studio GOAMAZING** (SA-MP / GOMAZING, gamemode `gomazing`).
Работает на GitHub Pages без бэкенда: играет MP3 прямо из репозитория и отдаёт те же ссылки игровому серверу.

Личный кабинет (вход по нику и паролю игрового аккаунта, загрузка своей музыки): <https://gomazing-cabinet.vercel.app/> (отдельный проект `gomazing-cabinet`, в общий каталог сайта загруженные треки не попадают).

## Что внутри

```
index.html                  страница-плеер (каталог, поиск, очередь, громкость, shuffle, repeat)
assets/style.css            тёмная неоновая тема
assets/app.js               плеер без зависимостей
music/                      MP3-файлы (раздаются GitHub Pages)
tools/catalog.json          реестр треков: id, file, title, artist
tools/build_catalog.py      собирает tracks.json и audio-library.tsv
tools/make_demo_tracks.py   генератор оригинальных демо-треков (numpy + lameenc)
audio-library.tsv           готовый импорт для игрового сервера (генерируется)
tracks.json                 каталог для сайта (генерируется)
.github/workflows/pages.yml сборка каталога и деплой на GitHub Pages
```

## Локальный запуск

```powershell
cd gomazing-music
python -m pip install mutagen
python tools/build_catalog.py --base-url http://localhost:8080
python -m http.server 8080
```

Откройте <http://localhost:8080>.

## Как добавить трек

1. Положите файл в `music/`, например `music/my-track.mp3`.
   Имя файла — латиница, цифры, дефис/подчёркивание, без пробелов; формат `.mp3`.
2. Добавьте запись в `tools/catalog.json`:

```json
{ "id": 1004, "file": "music/my-track.mp3", "title": "Название трека", "artist": "Исполнитель" }
```

   Правила (те же, что у сервера): `id` — уникальное целое > 0; `title` — 5–96 байт UTF-8;
   `artist` — до 96 байт; длительность определяется автоматически из MP3 (mutagen).
3. Закоммитьте и запушьте в ветку `main`. Workflow пересоберёт `tracks.json`,
   `audio-library.tsv` и опубликует сайт.

Проверить сборку локально без GitHub:

```powershell
python tools/build_catalog.py --base-url https://<username>.github.io/<repo>
```

## Подключение к игровому серверу

Игровой сервер (`Server/include/gomazing_audio.inc`) читает каталог из MySQL-таблицы
`gomazing_audio_tracks` и умеет импортировать `audio-library.tsv` из своего корня:

```
id|title|artist|duration_ms|url
1001|Night Drive|GOMAZING Demo|49894|https://<username>.github.io/<repo>/music/night-drive.mp3
```

Варианты подключения:

* **Через TSV:** скачать `audio-library.tsv` с опубликованного сайта
  (`https://<username>.github.io/<repo>/audio-library.tsv`), положить в корень сервера
  рядом с `gomazing.amx` и выполнить в игре `/audioreload` (админ 7 уровня) либо
  перезапустить сервер.
* **Напрямую в БД:** вставить/обновить строки в `gomazing_audio_tracks` (`account_id = 0`,
  `active = 1`) и увеличить `revision` в `gomazing_audio_catalog_state` — сервер
  опрашивает ревизию каждые 5 секунд и подхватывает треки без рестарта.

Требования сервера к ссылке (`AudioSafeURL`): прямой `https://`, длина 15–384 ASCII-символа,
без пробелов, кириллицы и символов `| \ " '`. GitHub Pages отдаёт MP3 по прямым ссылкам
с корректным `Content-Type`, поэтому подходит без прокси.

Как включить музыку в игре:

1. Зайти через **GOMAZING Launcher** (ванильный SA-MP кикается).
2. Админ 7 выдаёт предмет: `/giveaudio ID` (или ставит систему: `/setaudio VEH 1`).
3. Сесть за руль личного авто → `TAB → Аудиосистема → Использовать → подтвердить`.
4. `/music` — добавить треки в плейлист (до 20), `/audio` — открыть плеер.
   Слышно в радиусе 30 м, управлять может любой пассажир.

## Деплой на GitHub Pages

1. Создайте публичный репозиторий (например, `gomazing-music`) и загрузите содержимое этой папки в ветку `main`.
2. В настройках репозитория: **Settings → Pages → Build and deployment → Source: GitHub Actions**.
3. После пуша workflow `Deploy GOMAZING Music` соберёт каталог и опубликует сайт
   по адресу `https://<username>.github.io/<repo>/`.
4. Если репозиторий называется `<username>.github.io`, сайт будет доступен в корне
   `https://<username>.github.io/`.

## Ограничения GitHub Pages и права

* GitHub Pages — бесплатный статический хостинг с мягкими лимитами: сайт до 1 ГБ,
  файл до 100 МБ, трафик ~100 ГБ/мес. Для большой фонотеки лучше использовать отдельный
  медиахостинг/CDN, а сайт оставить каталогом.
* Загружайте только ту музыку, на которую у проекта есть права (собственные треки,
  CC0/CC-BY с указанием авторства, лицензионные библиотеки). Демо-треки в `music/`
  синтезированы скриптом `tools/make_demo_tracks.py` и являются оригинальными.

## Лицензия

Код сайта — MIT. Демо-треки (`music/night-drive.mp3`, `music/neon-rain.mp3`,
`music/sunset-cruiser.mp3`) — оригинальная генерация, распространяются свободно.
