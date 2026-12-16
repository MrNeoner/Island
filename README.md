<div align="center">

<img src="icon.png" width="76" alt="Island">

# Island

Динамический островок в верхней части экрана для Windows.  
[Скачать v1.2.0](https://github.com/MrNeoner/Island/releases/latest/download/Island_Setup.exe) · [Все релизы](https://github.com/MrNeoner/Island/releases) · [English version](#english)

<br>

<table>
  <tr>
    <td align="center"><img src="docs/music_v11.png" width="420" alt="Island Music"><br><sub>Музыка, адаптация под обложку, ASCII-фон, Shuffle, Repeat и лайки</sub></td>
    <td align="center"><img src="docs/shelf.png" width="420" alt="Island Shelf"><br><sub>Полка файлов и синхронизация с Drop</sub></td>
  </tr>
  <tr>
    <td align="center"><img src="docs/clipboard.png" width="420" alt="Island Clipboard"><br><sub>Умный буфер обмена</sub></td>
    <td align="center"><img src="docs/timer.png" width="420" alt="Island Timer"><br><sub>Таймер с ручным вводом времени</sub></td>
  </tr>
</table>

</div>

---

## Скачать

Автономный установщик Windows (`Island_Setup.exe`, ~32 МБ, не требует Python):

- [Скачать Island v1.2.0 для Windows](https://github.com/MrNeoner/Island/releases/latest/download/Island_Setup.exe)
- [Все релизы](https://github.com/MrNeoner/Island/releases)

Установщик добавляет **Island** в поиск Windows (`Win -> Island`) и опционально включает автозапуск при старте системы.

## Возможности

- **Музыка, визуализатор и живой текст песен** — управление треками для Spotify, Яндекс Музыки, SoundCloud, Apple Music и браузеров (Windows SMTC), живой FFT-эквалайзер (WASAPI loopback), плавная перемотка, кнопки **Shuffle**, **Repeat** (`Выкл / Плейлист / 1 трек`), **Лайк** через Spotify OAuth2 PKCE, синхронизированный текст песен (LRCLIB) в свёрнутом островке с 3 эффектами (**Заливка**, **Караоке**, **По буквам**) и настройкой сдвига синхронизации, а также полноценный режим просмотра текста в раскрытом плеере с плавным скроллом и перемоткой по клику на строку.
- **Погода в простое** — когда музыка не играет, рядом с часами отображается температура и векторная иконка погоды (Open-Meteo, без API-ключей, авто по IP или ручной город в настройках).
- **Discord Rich Presence** — статус «Слушает ...» с названием текущего плеера, обложкой, альбомом, живым прогресс-баром и кликабельными ссылками на трек, артиста и альбом (подключается со своим Application ID в настройках).
- **Живые 2D ASCII-фоны и цвета из обложки** — процедурные фоны (**Облачка**, **Волны**, **Сакура**, **Звёзды**, **Выкл**) с кэшированием тайлов и экспериментальный режим адаптации палитры островка под цвета обложки трека.
- **Полка файлов (File Shelf)** — перетаскивай файлы, картинки или текст на островок и вытягивай обратно в Telegram, браузер или любую папку. Поддерживает двустороннюю синхронизацию с **Drop**.
- **Умный буфер обмена** — история последних скопированных фрагментов с вставкой в один клик.
- **Таймер, режим «Фокус 25/5» и монитор системы** — пресеты, циклический режим **25/5** (фокус → перерыв 5 мин), ввод своего времени кликом по циферблату, мягкий синтезированный звонок и визуальное уведомление в островке по завершении, а также загрузка CPU/RAM в реальном времени.
- **Плавность 120 FPS и продуманный UI** — пружинная физика раскрытия, 6 тем оформления (`Сакура`, `Керамика`, `Тёплый крем`, `Матча`, `Эспрессо`, `OLED Чёрный`), 5 встроенных FreeType-шрифтов с автоподбором японских шрифтов, верхний язычок быстрого открытия при скрытии, бенто-окно настроек с живым превью текста и проверкой обновлений с GitHub.
- **Два языка интерфейса** — мгновенное переключение между русским и английским.

## Запуск из исходников

```bash
pip install -r requirements.txt
python island.py
```

---

<a id="english"></a>

<div align="center">

# Island

A dynamic top-center utility island for Windows.  
[Download v1.2.0](https://github.com/MrNeoner/Island/releases/latest/download/Island_Setup.exe) · [All Releases](https://github.com/MrNeoner/Island/releases)

</div>

## Features

- **Music, Visualizer & Live Lyrics** — universal media controls via Windows SMTC (Spotify, YouTube Music, SoundCloud, Apple Music, browsers), real-time WASAPI loopback FFT equalizer, smooth timeline scrubbing, **Shuffle**, **Repeat** (`Off / List / Track`), **Like** via official Spotify OAuth2 PKCE, synced compact-pill lyrics (LRCLIB) with 3 reveal effects (**Fill**, **Karaoke**, **Typewriter**) and manual sync offset, plus an expanded multi-line scrolling lyrics view with click-to-seek.
- **Idle Weather** — displays current temperature and crisp vector weather icons next to the clock when idle (powered by Open-Meteo, no API key required, auto IP detection or custom city in Settings).
- **Discord Rich Presence** — native Listening status with active player name, album art, album title, live timestamps, and clickable track/artist/album links (opt-in with your own Application ID in Settings).
- **Live 2D ASCII Backgrounds & Cover Color Sync** — cached procedural backgrounds (**Clouds**, **Waves**, **Sakura**, **Stars**, **Off**) plus an experimental Cover Colors mode that adapts the island palette to the current album art.
- **File Drop Shelf** — drop files, images, or text onto the island and drag them straight into any app, with two-way sync to **Drop**.
- **Smart Clipboard** — instant access to recent clipboard history with one-click paste.
- **Timer, Focus 25/5 & System Monitor** — presets, **25/5** focus-and-break cycle, custom click-to-edit timer input, synthesized crystalline chime with visual Island completion alert, and live CPU/RAM metrics.
- **120 FPS & Polished UI** — silky spring animations, 6 curated themes (`Sakura`, `Ceramic`, `Warm Cream`, `Matcha`, `Espresso`, `OLED Black`), 5 bundled FreeType fonts with weight-matched Japanese font pairing, smooth top-edge peek tab when hidden, bento-grid Settings with live lyrics preview, and GitHub update checker.
- **Bilingual UI** — instant switching between Russian and English.

## Run from Source

```bash
pip install -r requirements.txt
python island.py
```

## License

MIT — see [LICENSE](LICENSE).
